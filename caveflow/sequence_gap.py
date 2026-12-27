"""Screen missing runs against a fixed component and export local COLMAP candidates."""
import argparse
from pathlib import Path
import numpy as np

from . import sequence_candidates as candidates
from . import sequence_flanks as flanks
from . import sequence_recover as recover
from .__main__ import sha, write
from .sequence_candidates import features, inventory, read, stamp
from .sequence_network import fingerprints, save_group
from .storage import parse_paths


def gaps(names, placed):
    i=0
    while i<len(names):
        if names[i] in placed:
            i+=1
            continue
        start=i
        while i<len(names) and names[i] not in placed:
            i+=1
        yield dict(missing=names[start:i],left=names[start-1] if start else None,
                   right=names[i] if i<len(names) else None)


def screen(names,placed,poses,tests):
    edges={(v['first'],v['second']):v for v in tests}
    result=[]
    for gap in gaps(names,placed):
        chain=[gap['left'],*gap['missing'],gap['right']]
        reasons=[]
        if None in chain:
            reasons.append('No two-sided overlap')
        else:
            for n in chain:
                if n not in poses or poses[n]['reasons'] or 'matrix' not in poses[n]:
                    reasons.append('Pose hold '+n)
            for a,b in zip(chain,chain[1:]):
                if not edges.get((a,b),{}).get('ok'):
                    reasons.append('Unchecked or rejected edge '+a+' / '+b)
        result.append(dict(gap,reasons=reasons,status='hold' if reasons else 'candidate'))
    return result


def verify_fixed(original,saved):
    if not saved.is_valid() or set(original.points3D)!=set(saved.points3D):
        raise ValueError('Changed reference point set')
    for i,im in original.images.items():
        copy=saved.images[i]
        if (copy.name!=im.name or copy.camera_id!=im.camera_id or
                not np.array_equal(copy.camera.params,im.camera.params) or
                not np.allclose(copy.cam_from_world().matrix(),im.cam_from_world().matrix(),
                                rtol=0,atol=1e-10)):
            raise ValueError('Changed reference camera')
    for k,point in original.points3D.items():
        copy=saved.points3D[k]
        old={(v.image_id,v.point2D_idx) for v in point.track.elements}
        kept={(v.image_id,v.point2D_idx) for v in copy.track.elements if v.image_id in original.images}
        if old!=kept or not np.array_equal(point.xyz,copy.xyz):
            raise ValueError('Changed reference observation or point')


def append(pc,fixed,info,query,names,out):
    if set(names)&{im.name for im in fixed.images.values()}:
        raise ValueError('Duplicate image name in candidate')
    merged=pc.Reconstruction(fixed)
    cid=max(merged.cameras.keys())+1
    cam=pc.Camera(camera_id=cid,model=info['camera'],params=info['params'],
                  width=info['size'][0],height=info['size'][1])
    merged.add_camera_with_trivial_rig(cam)
    counts={}
    for name,_,xy,_ in features(query,names):
        row=info['photos'][name]
        mat=np.asarray(row['matrix'])
        pose=pc.Rigid3d(pc.Rotation3d(mat[:,:3]),mat[:,3])
        iid=max(merged.images.keys())+1
        im=pc.Image(name=name,camera_id=cid,image_id=iid,keypoints=xy.astype(float))
        merged.add_image_with_trivial_frame(im,pose)
        observations=[(i,k) for i,k,_,_,ok in row['tracks'] if ok]
        xyz=np.array([fixed.points3D[k].xyz for _,k in observations])
        uv=xy[[i for i,_ in observations]]
        err=recover.errors(mat,xyz,uv,cam)
        if len(err)<24 or np.max(err)>12.0001:
            raise ValueError('Unverified candidate observations')
        for j,k in observations:
            merged.add_observation(k,pc.TrackElement(iid,j))
        counts[name]=len(err)
    verify_fixed(fixed,merged)
    summary=save_group(merged,out,'Local camera recovery')
    saved=pc.Reconstruction(out/'model')
    verify_fixed(fixed,saved)
    for im in saved.images.values():
        if im.name in counts and im.num_points3D!=counts[im.name]:
            raise ValueError('Candidate observations did not survive export')
    return dict(summary,observations=counts)


def registration(query):
    import pycolmap as pc
    placed=set()
    hashes={}
    for path in (query/'models').iterdir():
        if path.is_dir() and path.name.isdecimal():
            hashes[path.name]=fingerprints(path)
            rec=pc.Reconstruction(path)
            if not rec.is_valid():
                raise ValueError('Invalid query component')
            placed.update(im.name for im in rec.images.values() if im.has_pose)
    if not hashes or not placed.issubset(inventory(query)):
        raise ValueError('Check registered query components')
    return placed,hashes


def run(query,reference,calibration,out,component,model=0,span=None):
    import pycolmap as pc
    if component<0 or model<0 or out.exists() or any(
            out.resolve().is_relative_to(p.resolve()) for p in (query,reference,calibration)):
        raise ValueError('Choose a separate new output and nonnegative IDs')
    placed,source=registration(query)
    names=list(inventory(query))
    if span:
        names=names[names.index(span[0]):names.index(span[1])+1]
    if not names or not any(g['left'] and g['right'] for g in gaps(names,placed)):
        raise ValueError('Choose a span with a missing photo between registered neighbours')
    candidates.run(query,reference,out/'matches',model,span)
    recover.run(query,reference,calibration,out/'matches',out/'fit',component,robust=True)
    flanks.run(query,reference,out/'fit',out/'checks')
    poses=out/'fit/poses.json'
    info=read(poses)
    evidence=out/'checks/flanks.json'
    checks=read(evidence)
    if sha(poses)!=checks['poses'] or list(info['photos'])!=names:
        raise ValueError('Mismatched pose evidence')
    groups=screen(names,placed,info['photos'],checks['edges'])
    selected=set()
    for group in groups:
        if not group['reasons']:
            selected.update([group['left'],*group['missing'],group['right']])
    report=dict(scope='Local poses only, no transform of existing components',
                units='arbitrary',query_components=source,gaps=groups,
                pose_sha256=sha(poses),flanks_sha256=sha(evidence))
    origin=reference/'models'/str(model)
    if selected:
        report['candidate']=append(pc,pc.Reconstruction(origin),info,query,
                                   [n for n in names if n in selected],out/'candidate')
    if (registration(query)!=(placed,source) or fingerprints(origin)!=info['inputs']['model'] or
            stamp(query)!=info['inputs']['query'] or stamp(reference)!=info['inputs']['reference']):
        raise ValueError('Changed source, discard this unfinalized candidate')
    write(out/'report.json',report)
    print(groups,flush=True)
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for arg in ('query','reference','calibration','out'):
        parser.add_argument(arg,type=Path)
    parser.add_argument('--model',type=int,default=0)
    parser.add_argument('--component',type=int,required=True,help='Independent lens calibration model ID')
    parser.add_argument('--span',nargs=2,help='First and last query filenames, inclusive')
    run(**vars(parse_paths(parser,writes='',exports='out')))
