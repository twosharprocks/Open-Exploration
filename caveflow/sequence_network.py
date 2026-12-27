"""Assemble independently verified components in separate, non-destructive local frames."""
import argparse
import json
from pathlib import Path
import re

import numpy as np

from .__main__ import sha, write
from .sequence_bundle import gate
from .sequence_edge import rigid_gate
from .sequence_review import cloud
from .storage import parse_paths
from .web_view import export


def read(path):
    return json.loads(path.read_bytes())


def fingerprints(path):
    return {p.name:sha(p) for p in path.glob('*.bin')}


def identity(stream, model, hashes):
    if not hashes:
        raise ValueError('No model binaries')
    return stream, model, tuple(sorted(hashes.items()))


def eligible(data):
    trials=data.get('trials',[])
    if (data['status'] not in ('similarity','adjusted') or data['reasons'] or
            len(trials)!=3 or trials[0]['seed']==trials[1]['seed'] or not data.get('span')
            or trials[0]['tests']==trials[1]['tests']):
        return False
    for t in trials:
        if len(t['tests'])<15 or len(t['train'])<30:
            return False
        for side in range(2):
            if {p[side] for p in t['train']} & {p[side+1] for p in t['tests']}:
                raise ValueError('Training and test tracks overlap')
        if data['status']=='similarity':
            if rigid_gate(t['before']):
                return False
        elif t['solver']['termination']!='CONVERGENCE' or gate(t['before'],t['after']):
            return False
    return True


def similarity(pc,t):
    s=t['initial']
    r=np.asarray(s['rotation'])
    if (not np.isfinite(s['scale']) or s['scale']<=0 or not np.isfinite(s['translation']).all()
            or not np.allclose(r.T@r,np.eye(3),atol=1e-7) or np.linalg.det(r)<.99999):
        raise ValueError('Invalid similarity')
    return pc.Sim3d(s['scale'],pc.Rotation3d(r),np.array(s['translation']))


def repeated_views(master, child):
    prior={im.name:im for im in master.images.values()}
    shared=[(prior[im.name],im) for im in child.images.values() if im.name in prior]
    if not shared:
        return dict(count=0)
    depth=float(np.median([np.linalg.norm(pt.xyz-child.images[pt.track.elements[0].image_id]
                                        .projection_center()) for pt in child.points3D.values()]))
    if not np.isfinite(depth) or depth<=0:
        raise ValueError('Invalid component depth')
    pos=max(np.linalg.norm(a.projection_center()-b.projection_center())/depth for a,b in shared)
    angle=max(np.degrees(a.cam_from_world().rotation.angle_to(b.cam_from_world().rotation))
              for a,b in shared)
    return dict(count=len(shared),max_relative=float(pos),max_degrees=float(angle))


def compatible(check):
    return not check['count'] or (check['count']>=3 and
        check['max_relative']<=.025 and check['max_degrees']<=1.)


def append_model(pc,master,child):
    """Import the new exposures only. Do not fuse or move any existing tracks."""
    prior={im.name for im in master.images.values()}
    ids={}
    cameras={}
    for i in sorted(child.reg_image_ids()):
        im=child.images[i]
        if im.name in prior:
            continue
        if im.camera_id not in cameras:
            c=child.cameras[im.camera_id]
            cid=max(master.cameras.keys(),default=0)+1
            master.add_camera_with_trivial_rig(pc.Camera(camera_id=cid,model=c.model,
                width=c.width,height=c.height,params=c.params.copy()))
            cameras[im.camera_id]=cid
        iid=max(master.images.keys(),default=0)+1
        new=pc.Image(name=im.name,image_id=iid,camera_id=cameras[im.camera_id],
                     keypoints=np.array([p.xy for p in im.points2D]))
        master.add_image_with_trivial_frame(new,im.cam_from_world())
        ids[i]=iid
    n=0
    for pid in sorted(child.points3D):
        point=child.points3D[pid]
        elements=[pc.TrackElement(ids[e.image_id],e.point2D_idx)
                  for e in point.track.elements if e.image_id in ids]
        if len(elements)>=2:
            master.add_point3D(point.xyz,pc.Track(elements),point.color)
            n+=1
    if not ids or not n or min(master.images[i].num_points3D for i in ids.values())<12:
        raise ValueError('Too few independent new observations')
    return dict(added_images=len(ids),added_points=n)


def initial_model(pc,item,streams,raw):
    base=Path(item['path'])
    if 'decision' in item:
        report=base/'report.json'
        decision=read(Path(item['decision']))
        if decision['status']!='passed-local-checks' or sha(report)!=decision['trials'][0]:
            raise ValueError('Unverified start')
        meta=read(report)
        approved=meta['status']=='candidate' and not meta['reasons']
        hashes=meta['source_hashes']
        expected=meta['output_hashes']
    else:
        report=base/'edge.json'
        meta=read(report)
        if meta['status']=='similarity' and eligible(meta):
            keys=list(zip(meta['streams'],meta['models']))
            if [raw[k][1] for k in keys]!=meta['hashes']:
                raise ValueError('Similarity source mismatch')
            a,b=[pc.Reconstruction(raw[k][0]) for k in keys]
            for rec,k in zip((a,b),keys):
                for im in rec.images.values():
                    im.name=streams[k[0]]+'/'+im.name
            transform=similarity(pc,meta['trials'][0])
            a.transform(transform)
            append_model(pc,b,a)
            poses={identity(*k,raw[k][1]):t for k,t in zip(keys,(transform,pc.Sim3d()))}
            return b,poses,keys,sha(report)
        approved=meta['status']=='adjusted' and eligible(meta)
        hashes=meta['hashes']
        expected=meta['adjusted_hashes']
    keys=list(zip(meta['streams'],meta['models']))
    if (not approved or fingerprints(base/'model')!=expected or
            [raw[k][1] for k in keys]!=hashes):
        raise ValueError('Root or source identity mismatch')
    placed={}
    for side,p in item.get('views',{}).items():
        view=Path(p)
        src=read(view/'origin.json')
        k='AB'.index(side)
        if (src['parent']!=sha(report) or src['side']!=side or fingerprints(view)!=src['hashes']
                or (src['stream'],src['model'])!=keys[k]):
            raise ValueError('Incompatible root view')
        placed[identity(*keys[k],src['hashes'])]=pc.Sim3d()
    master=pc.Reconstruction(base/'model')
    for im in master.images.values():
        side,name=im.name.split('/',1)
        im.name=streams[keys['AB'.index(side)][0]]+'/'+name
    return master,placed,keys,sha(report)


def place(pc,master,placed,used,raw,streams,edges):
    """Grow a verified root through independently validated unchanged-shape links."""
    added=[]
    for _ in range(len(raw)):
        options=[]
        for path,meta in edges:
            keys=[identity(s,i,h) for s,i,h in zip(meta['streams'],meta['models'],meta['hashes'])]
            for k in (0,1):
                target=keys[1-k][:2]
                if (keys[k] not in placed or target in used or
                        keys[1-k]!=identity(*target,raw[target][1])):
                    continue
                options.append((meta['rocks'],str(path),k,target,keys[k],meta))
        if not options:
            break
        for _,path,k,target,parent,meta in sorted(options,reverse=True):
            source=pc.Reconstruction(raw[target][0])
            for im in source.images.values():
                im.name=streams[target[0]]+'/'+im.name
            checks=[]
            for trial in meta['trials']:
                transform=similarity(pc,trial)
                total=placed[parent]*(transform.inverse() if k==0 else transform)
                child=pc.Reconstruction(source)
                child.transform(total)
                checks.append(repeated_views(master,child))
                if len(checks)==1:
                    main=child
                    initial=total
            if not all(map(compatible,checks)) or checks[0]['count']==main.num_reg_images():
                continue
            trial=pc.Reconstruction(master)
            try:
                increase=append_model(pc,trial,main)
            except ValueError:
                continue
            master=trial
            used.add(target)
            placed[identity(*target,raw[target][1])]=initial
            added.append(dict(source=streams[target[0]],model=target[1],via=sha(Path(path)),
                              transform=initial.matrix().tolist(),shared=checks,**increase))
            break
        else:
            break
    return master,added


def save_group(master,out,title):
    import pycolmap as pc
    dest=out/'model'
    dest.mkdir(parents=True)
    master.update_point_3d_errors()
    master.write_binary(dest)
    loaded=pc.Reconstruction(dest)
    poses={im.name:im.cam_from_world().matrix() for im in master.images.values()}
    if (len(poses)!=loaded.num_reg_images() or loaded.num_points3D()!=master.num_points3D()
            or any(not np.allclose(im.cam_from_world().matrix(),poses[im.name],rtol=0,atol=1e-10)
                   for im in loaded.images.values())):
        raise ValueError('Saved geometry did not round-trip')
    scene=cloud(list(loaded.points3D.values()))
    if scene is None:
        raise ValueError('No reviewable geometry')
    export(scene,out/'preview.html',title+' • unscaled')
    return dict(images=len(poses),points=loaded.num_points3D(),preview_points=len(scene.xyz),
                hashes=fingerprints(dest),preview_sha256=sha(out/'preview.html'))


def assemble(plan,out):
    spec=read(plan)
    streams={}
    raw={}
    inputs=0
    registered=set()
    for label,folder in spec['streams'].items():
        if not re.fullmatch(r'[A-Za-z0-9_-]+',label):
            raise ValueError('Invalid stream label')
        root=Path(folder)
        key=sha(root/'input.json')
        if key in streams or out.resolve().is_relative_to(root.resolve()):
            raise ValueError('Duplicate input or output inside a stream')
        streams[key]=label
        inputs+=len(read(root/'input.json')['images'])
        for p in sorted((root/'models').iterdir()):
            if p.is_dir() and p.name.isdigit():
                import pycolmap as pc
                raw[key,int(p.name)]=(p,fingerprints(p))
                rec=pc.Reconstruction(p)
                registered.update(label+'/'+im.name for im in rec.images.values() if im.has_pose)
    edges=[]
    evidence=[]
    for path in spec['edges']:
        p=Path(path)/'edge.json'
        item=read(p)
        evidence.append(dict(streams=[streams[s] for s in item['streams']],models=item['models'],
                             status=item['status'],reasons=item['reasons'],sha256=sha(p)))
        if item['status']=='similarity' and eligible(item):
            edges.append((p,item))
    out.mkdir(parents=True)
    if spec['roots'] and not raw:
        raise ValueError('Missing original camera models')
    used=set()
    exposures=set()
    results=[]
    for i,item in enumerate(spec['roots']):
        master,placed,keys,digest=initial_model(pc,item,streams,raw)
        if used.intersection(keys):
            raise ValueError('Repeated root components')
        used.update(keys)
        before={im.name:im.cam_from_world().matrix() for im in master.images.values()}
        master,additions=place(pc,master,placed,used,raw,streams,edges)
        names={im.name for im in master.images.values()}
        if any(im.name in before and not np.allclose(before[im.name],im.cam_from_world().matrix(),
                rtol=0,atol=1e-10) for im in master.images.values()):
            raise ValueError('Protected camera moved')
        exposures.update(names)
        info=save_group(master,out/f'group-{i+1}',item['title'])
        results.append(dict(root=digest,additions=additions,**info))
        print(i+1,info['images'],info['points'],flush=True)
    if not exposures<=registered:
        raise ValueError('Unexpected exposure')
    for p,h in raw.values():
        if fingerprints(p)!=h:
            raise ValueError('Input component changed')
    report=dict(plan=sha(plan),groups=results,registered=len(registered),inputs=inputs,
                components=len(raw),incorporated=len(used),unique_images=len(exposures),
                unplaced=[[streams[k],m] for k,m in raw if (k,m) not in used],
                evidence=evidence,units='Independent local frames, arbitrary scale')
    write(out/'network.json',report)
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('plan',type=Path)
    p.add_argument('out',type=Path)
    assemble(**vars(parse_paths(p,writes='',exports='out')))


if __name__=='__main__':
    main()
