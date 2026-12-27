"""Build a supported surface and depth-count view from one local stereo reconstruction."""
import argparse
import json
from pathlib import Path
import shutil

import numpy as np

from .__main__ import sha
from .holdout import camera
from .model import read_ply, glb
from .photopoint import lenses
from .selection import views


def requirements():
    try:
        from scipy.spatial import cKDTree
        from scipy.sparse.csgraph import connected_components
    except ImportError as exc:
        raise ValueError('Install SciPy with python -m pip install ".[surfaces]"') from exc
    return cKDTree


def inspect_inputs(root):
    poses = views(root/"sparse",with_camera=True)
    if len(poses)<2:
        raise ValueError("Need at least two camera poses")
    names = ["mesh.ply","fused.ply","sparse/images.bin","sparse/cameras.bin"]
    names.extend("stereo/depth_maps/"+k+".photometric.bin" for k in sorted(poses))
    inputs = {}
    for name in names:
        path = root/name
        if path.resolve(strict=True)!=path or not path.is_relative_to(root):
            raise ValueError("Unexpected link in stereo input")
        inputs[name] = sha(path)
    return poses,inputs


def votes(root,x,poses,inputs,progress):
    """Count compatible target depth maps and require a separated viewing direction."""
    from .recovery import depth_map
    cams = lenses(root/"sparse/cameras.bin")
    hits = np.zeros(len(x),np.int32)
    first = np.zeros_like(x,dtype=float)
    separated = np.zeros(len(x),bool)
    for j,key in enumerate(sorted(poses),1):
        if j==1 or j%10==0 or j==len(poses):
            progress(f"Checking depth map {j} of {len(poses)}")
        pose,_,cam = poses[key]
        lens = cams.get(cam)
        if lens is None or lens.model not in (0,1):
            raise ValueError("Use undistorted COLMAP pinhole views")
        (fx,fy),(cx,cy),_ = lens.parts()
        width,height = lens.size
        name = "stereo/depth_maps/"+key+".photometric.bin"
        if (root/name).stat().st_size > width*height*4+64:
            raise ValueError("Oversized depth map")
        depth = depth_map(root/name,inputs[name])
        if depth.shape!=(height,width):
            raise ValueError("Depth map and camera dimensions differ")
        r,centre = camera(pose)
        a,b,c = r @ x.T + np.asarray(pose[4:])[:,None]
        u,v = a*fx+cx*c,b*fy+cy*c
        ids = np.flatnonzero((c>0)&(u>=0)&(v>=0)&(u<c*width)&(v<c*height))
        z = c[ids]
        d = depth[(v[ids]/z).astype(int),(u[ids]/z).astype(int)]
        ids = ids[np.abs(z-d)<=.02*z]
        rays = x[ids]-centre
        rays /= np.linalg.norm(rays,axis=1)[:,None]
        new = hits[ids]==0
        first[ids[new]] = rays[new]
        dots = np.sum(first[ids]*rays,axis=1)
        separated[ids] |= (dots<np.cos(np.deg2rad(2))) & (dots>0)
        hits[ids] += 1
    return hits,separated


def screen(points,colors,x,faces,check):
    """Keep only close, depth-supported, edge-connected patches. Never bridge holes."""
    from .recovery_mesh import cluster_filter
    tree = requirements()
    if len(points)<3 or colors is None or faces is None or not len(faces):
        raise ValueError("Need a coloured fused cloud and triangle mesh")
    cloud = tree(points)
    dist,idx = cloud.query(x,k=3,workers=2)
    tri = x[faces]
    edges = np.linalg.norm(tri-np.roll(tri,1,axis=1),axis=2)
    unit = float(np.median(edges))
    if not np.isfinite(unit) or unit<=0:
        raise ValueError("Degenerate mesh spacing")
    centres = tri.mean(1)
    near = cloud.query(centres,workers=2)[0]
    area = np.linalg.norm(np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]),axis=1)/2
    close = ((edges.max(1)<3*unit)&(area>unit**2*.001)&(near<unit)&
             (dist[:,0][faces].max(1)<1.5*unit))
    if not close.any():
        raise ValueError("No triangles near the observed cloud")
    hits,wide = check(centres[close])
    keep = np.flatnonzero(close)[wide]
    connected = cluster_filter(faces[keep],np.ones(len(keep)),hits[wide]>=3,50)
    keep = keep[connected]
    counts = hits[wide][connected]
    if not len(keep):
        raise ValueError("Insufficient depth support. Check overlap and alignment.")
    sel,ids = np.unique(faces[keep],return_inverse=True)
    weights = 1/(.02*unit+dist[sel])
    rgb = np.rint((colors[idx[sel]]*weights[:,:,None]).sum(1)/weights.sum(1)[:,None]).astype('u1')
    stats = dict(points=len(points),triangles=len(faces),median_edge=unit,
                 near=int(close.sum()),separated=int(wide.sum()),retained=len(keep),
                 raw_area_kept_pct=float(100*area[keep].sum()/area.sum()),
                 depth_counts=dict(two=int((counts==2).sum()),three_to_five=int(((counts>=3)&(counts<6)).sum()),
                                   six_or_more=int((counts>=6).sum())))
    return x[sel],rgb,ids.reshape(-1,3),counts,keep,stats


def support_scene(x,ids,counts):
    # Separate colours at class boundaries without changing triangle positions.
    labels = np.digitize(counts,[3,6])
    palette = np.array([[216,119,65],[113,135,165],[49,196,161]],'u1')
    keys,indices = np.unique(ids+labels[:,None]*len(x),return_inverse=True)
    return x[keys%len(x)],palette[keys//len(x)],indices.reshape(-1,3)


def build(source,output,*,reserve=50,expected=None,progress=print,calibration=None):
    from .preview import Scene, read_export
    from .web_view import export
    from . import __version__
    requirements()
    root = Path(source).resolve(strict=True)
    dest = Path(output).resolve()
    if dest.exists() or dest.is_relative_to(root):
        raise ValueError("Choose a fresh review folder outside the stereo workspace")
    ancestor = next(p for p in dest.parents if p.exists())
    budget = 2**30 + 12*(root/"mesh.ply").stat().st_size
    if not 0<=reserve<=100000 or shutil.disk_usage(ancestor).free<reserve*2**30+budget:
        raise ValueError("Check the free-space reserve for surface exports")
    progress("Verifying stereo inputs")
    poses,inputs = inspect_inputs(root)
    if expected is not None and (inputs["mesh.ply"]!=expected["mesh"] or inputs["fused.ply"]!=expected["cloud"]):
        raise ValueError("Dense result changed since fusion")
    points,colors,_ = read_ply(root/"fused.ply",max_vertices=20_000_000)
    x,_,faces = read_ply(root/"mesh.ply")
    progress("Checking triangle lengths and distances from the cloud")
    xyz,rgb,ids,counts,keep,stats = screen(points,colors,x,faces,
        lambda centres:votes(root,centres,poses,inputs,progress))
    dest.mkdir(parents=True)
    np.savez(dest/"triangles.npz",source_index=keep,depth_views=counts)
    def output_scene(label,title,arr,units="units"):
        progress("Writing "+title)
        scene = Scene(*arr,units=units).validate()
        path = dest/(label+".glb")
        glb(path,scene.xyz,scene.rgb,scene.faces,4,unscaled=units!="m")
        saved = read_export(path)
        if (saved.units!=units or not np.array_equal(saved.xyz,scene.xyz.astype("<f4"))
                or not np.array_equal(saved.rgb,scene.rgb) or not np.array_equal(saved.faces,scene.faces)):
            raise ValueError("Export failed geometry or colour verification")
        export(scene,dest/(label+".html"),title)
    output_scene("model","Checked surface · local units",(xyz,rgb,ids))
    output_scene("support","Depth views · Orange 2 · Blue 3–5 · Green 6 or more",support_scene(xyz,ids,counts))
    if calibration is not None:
        scale=calibration["metres_per_input_unit"]
        centre=np.array(calibration["origin"],float)
        if (not np.isfinite(scale) or scale<=0 or centre.shape!=(3,) or not np.isfinite(centre).all()
                or calibration["reasons"] or len(calibration["check_ids"])<2):
            raise ValueError("Plate adjustment requires a passing scale check")
        stats["plate_scale"]={k:calibration[k] for k in ("metres_per_input_unit","origin","fit_ids","check_ids")}
        output_scene("plate-scale","Plate scale · local metres · axes unverified",((xyz-centre)*scale,rgb,ids),"m")
    if inputs!=inspect_inputs(root)[1]:
        raise ValueError("Stereo inputs changed. Keep this attempt separate.")
    stats.update(views=len(poses),version=__version__,units="unscaled",inputs=inputs,
                 status="REVIEW",outputs={p.name:sha(p) for p in sorted(dest.iterdir())})
    with (dest/"review.json").open("x",encoding="utf8") as f:
        json.dump(stats,f,indent=2,allow_nan=False)
    return stats


def main():
    from .storage import parse_paths
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stereo",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--reserve-gib",type=float,default=50)
    args = parse_paths(parser,writes="",exports="output")
    try:
        stats = build(args.stereo,args.output,reserve=args.reserve_gib)
    except (ValueError,OSError) as exc:
        parser.error(str(exc))
    print(f"Retained {stats['retained']:,} triangles. Review model.html and support.html.")


if __name__=="__main__":
    main()
