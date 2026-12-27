"""Local fixed-intrinsic bundle adjustment for measured temporary survey plates."""
from collections import defaultdict
import shutil
import struct

import numpy as np

from . import photopoint as pp
from .selection import views


def tracks(folder, report):
    """Exclude entire feature tracks touching any known target, including check plates."""
    from .preview import residuals
    xyz,_,ids = residuals(folder/"points3D.bin")
    points = dict(zip(map(int,ids),xyz))
    obs = {}
    views(folder,observations=obs)
    regions = defaultdict(list)
    for item in report["plates"].values():
        for name,v in item["views"].items():
            regions[name].append(v["corners"])
    for v in report["excluded"]:
        regions[v["photo"]].append(v["corners"])
    blocked = set()
    by_id = defaultdict(dict)
    for name,measurements in obs.items():
        xy = measurements["xy"]
        for corners in regions[name]:
            corners = np.asarray(corners)
            margin = np.ptp(corners,axis=0).max()*.65 + 6
            near = ((xy>=corners.min(0)-margin)&(xy<=corners.max(0)+margin)).all(1)
            blocked.update(map(int,measurements["point"][near]))
        for p,key in measurements:
            if int(key) not in points:
                raise ValueError("Inconsistent sparse tracks")
            if name in by_id[int(key)]:
                blocked.add(int(key))
                continue
            by_id[int(key)][name] = p
    return {k:(points[k],row) for k,row in by_id.items() if k not in blocked and len(row)>=3}


def split(landmarks,frames):
    """Use a reproducible split by track. No pose estimates from the check set enter the fit."""
    selected = []
    names = sorted(frames)
    rng = np.random.default_rng(18)
    counts = defaultdict(int)
    for k in rng.permutation(sorted(landmarks)):
        x,marks = landmarks[k]
        if min(counts[n] for n in marks)>=80:
            continue
        if not all(np.isfinite(p).all() for p in marks.values()):
            continue
        try:
            if max(np.linalg.norm(frames[n].project(x)-p) for n,p in marks.items())>4:
                continue
        except ValueError:
            continue
        selected.append(int(k))
        for n in marks:
            counts[n]+=1
    check = {}
    reserved = selected[::5][:160]
    for k in reserved:
        try:
            result = pp.solve(frames,landmarks[k][1])
        except ValueError:
            continue
        if result["passed"]:
            check[k] = landmarks[k][1]
    train = {k:landmarks[k] for k in selected if k not in reserved}
    if len(check)<8 or len(train)<30:
        raise ValueError("Insufficient independent natural tracks")
    for n in names:
        if (sum(n in row for _,row in train.values())<8 or
                sum(n in row for row in check.values())<2):
            raise ValueError("Insufficient fit or check coverage at "+n)
    return train,check


def solve(frames, train, controls, scale):
    """Fit camera extrinsics, natural points and rigid rectangles. First pose fixes the frame."""
    from scipy.optimize import least_squares
    from scipy.sparse import coo_matrix
    from scipy.spatial.transform import Rotation
    names = sorted(frames)
    lens = frames[names[0]].lens
    if any(frames[n].lens!=lens for n in names):
        raise ValueError("Use a single calibrated lens")
    origin = frames[names[0]].centre
    initial_r = np.array([frames[n].rotation for n in names])
    initial_c = np.array([(frames[n].centre-origin)*scale for n in names])
    ci = {n:i for i,n in enumerate(names)}
    # Unknowns are metric offsets, except for dimensionless rotation vectors.
    nc = 6*(len(names)-1)
    nt = nc+3*len(train)
    vector = np.zeros(nt+6*len(controls))
    vector[nc:nt] = np.array([(p-origin)*scale for p,_ in train.values()]).ravel()
    cameras,features,observed,weights,blocks = [],[],[],[],[]
    def add(name,idx,p,weight,start,width):
        j = ci[name]
        cameras.append(j)
        features.append(idx)
        observed.append(p)
        weights.append(weight)
        blocks.append(list(range(start,start+width))+(list(range(6*j-6,6*j)) if j else []))
    for i,(_,marks) in enumerate(train.values()):
        for n,p in marks.items():
            add(n,i,p,1.,nc+3*i,3)
    local = []
    for i,item in enumerate(controls.values()):
        width,height,uncertainty = np.array(item["measurement_mm"])/1000
        if uncertainty/min(width,height)>.02:
            raise ValueError("Plate dimension uncertainty exceeds 2%")
        base = np.array([[-1,-1,0],[1,-1,0],[1,1,0],[-1,1,0]])*[width/2,height/2,0]
        local.append(base)
        x = (np.array([f["xyz"] for f in item["fits"][1:]])-origin)*scale
        rot = Rotation.align_vectors(x-x.mean(0),base)[0]
        start = nt+6*i
        vector[start:start+6] = np.r_[rot.as_rotvec(),x.mean(0)]
        for n in item["best"]:
            data = item["views"][n]
            w = 1/np.hypot(.5,data["min_side_px"]*uncertainty/min(width,height))
            for k,p in enumerate(data["corners"]):
                add(n,len(train)+4*i+k,p,w,start,6)
    cameras,features,observed = map(np.asarray,(cameras,features,observed))
    weights = np.array(weights)[:,None]
    local = np.array(local)
    rr = np.repeat(np.arange(len(blocks)),list(map(len,blocks)))
    cc = np.concatenate(blocks)
    pattern = coo_matrix((np.ones(len(rr)),(rr,cc)),shape=(len(blocks),len(vector))).tocsr()
    pattern = pattern[np.repeat(np.arange(len(blocks)),2)]

    def unpack(v):
        change = np.vstack([np.zeros(6),v[:nc].reshape(-1,6)])
        r = Rotation.from_rotvec(change[:,:3]).as_matrix() @ initial_r
        centres = initial_c+change[:,3:]
        plates = v[nt:].reshape(-1,6)
        corners = local @ Rotation.from_rotvec(plates[:,:3]).as_matrix().transpose(0,2,1)+plates[:,None,3:]
        return r,centres,np.vstack([v[nc:nt].reshape(-1,3),corners.reshape(-1,3)])

    def camera_points(v):
        r,c,x = unpack(v)
        return np.einsum("ijk,ik->ij",r[cameras],x[features]-c[cameras])

    def error(v):
        x = camera_points(v)
        return ((lens.pixel(x[:,:2]/np.maximum(x[:,2:],1e-7))-observed)*weights).ravel()

    fit = least_squares(error,vector,jac_sparsity=pattern,loss="soft_l1",f_scale=1.,
                        x_scale="jac",max_nfev=80,ftol=1e-7,xtol=1e-7,
                        tr_options={"atol":1e-8,"btol":1e-8})
    if not fit.success or not np.isfinite(fit.x).all() or np.any(camera_points(fit.x)[:,2]<=0):
        raise ValueError("No stable positive-depth solution")
    r,c,x = unpack(fit.x)
    updated = {n:pp.Frame(lens,r[i],c[i]/scale+origin) for i,n in enumerate(names)}
    cost = dict(evaluations=fit.nfev,initial_rms=float(np.sqrt(np.mean(error(vector)**2))),
                final_rms=float(np.sqrt(np.mean(error(fit.x)**2))))
    return updated,x[:len(train)]/scale+origin,cost


def plate_errors(frames,items,scale):
    from .tag_tri import reconstruct
    errors = {}
    for key,item in items.items():
        fresh = dict(views=item["views"])
        reconstruct(frames,fresh,("measured",*item["measurement_mm"]))
        errors[key] = float(max(abs(100*(scale/q-1)) for q in fresh["axis_m_per_unit"]))
    return errors


def rock_errors(frames,checks):
    values = {}
    for key,marks in checks.items():
        fit = pp.solve(frames,marks)
        if not fit["passed"]:
            raise ValueError("A reserved rock failed the projection check")
        values[str(key)] = max(fit["held_out_px"].values())
    return values


def evaluate(frames,landmarks,report,withhold):
    """Return a candidate only when disjoint checks support an improvement."""
    from scipy.spatial.transform import Rotation
    if report.get("metric") or report.get("synthetic"):
        raise ValueError("Only unscaled photographic components can enter this stage")
    items = {k:v for k,v in report["plates"].items()
             if k in report["account"]["fixed"] and "m_per_unit" in v}
    held = set(withhold)
    if len(held)<2 or not held<=items.keys():
        raise ValueError("Need all reserved plates fixed, measured and triangulated")
    if any(p["status"]!="Measured" or p["measurement_mm"][2]/min(p["measurement_mm"][:2])>.02
           for p in items.values()):
        raise ValueError("Check scale warnings and dimension uncertainty before adjustment")
    controls = {k:v for k,v in items.items() if k not in held}
    checks = {k:items[k] for k in sorted(held)}
    if len(controls)<2:
        raise ValueError("Need two or more measured fit plates in addition to checks")
    locations = np.array([p["fits"][0]["xyz"] for p in controls.values()])
    if np.linalg.norm(np.ptp(locations,axis=0))*np.median([p["m_per_unit"] for p in controls.values()])<.1:
        raise ValueError("Fit plates need distinct physical placements")
    factors = [v["m_per_unit"] for v in controls.values()]
    if max(factors)/min(factors)>1.10:
        raise ValueError("Check plate placement and calibration before fitting")
    scale = float(np.median(factors))
    train,rocks = split(landmarks,frames)
    before = plate_errors(frames,checks,scale)
    pre = rock_errors(frames,rocks)
    updated,points,cost = solve(frames,train,controls,scale)
    post = rock_errors(updated,rocks)
    after = plate_errors(updated,checks,scale)
    fit_error = plate_errors(updated,controls,scale)
    angle = max(np.degrees(Rotation.from_matrix(updated[k].rotation @ f.rotation.T).magnitude())
                for k,f in frames.items())
    span = np.linalg.norm(np.ptp([f.centre for f in frames.values()],axis=0))
    displacement = max(np.linalg.norm(updated[k].centre-f.centre) for k,f in frames.items())
    ratios = np.array([np.linalg.norm(updated[a].centre-updated[b].centre)/
                       np.linalg.norm(frames[a].centre-frames[b].centre)
                       for a,b in zip(sorted(frames),sorted(frames)[1:])
                       if np.linalg.norm(frames[a].centre-frames[b].centre)>1e-8*span])
    why = []
    old,new = np.median(list(before.values())),np.median(list(after.values()))
    if new>old*.95 or old-new<.05:
        why.append("No clear improvement over one global scale")
    if max(after.values())>2 or any(after[k]>before[k]+.1 for k in checks):
        why.append("Reserved plate discrepancy")
    if max(fit_error.values())>2:
        why.append("Fit plate dimensions disagree")
    if (max(post[k]-pre[k] for k in post)>.5 or
            any(np.percentile(list(post.values()),q)>np.percentile(list(pre.values()),q)+.1 for q in (50,90))):
        why.append("Reserved rock projections worsened")
    if (angle>5 or span<=0 or displacement>.10*span or not len(ratios)
            or np.any(np.abs(ratios-1)>.20)):
        why.append("Camera movement outside local adjustment limits")
    result = dict(fit_ids=list(controls),check_ids=sorted(held),metres_per_input_unit=scale,
                  origin=frames[sorted(frames)[0]].centre.tolist(),
                  fit_tracks=list(train),check_tracks=len(rocks),optimizer=cost,
                  held_plate_error_pct=dict(before=before,after=after),fit_plate_error_pct=fit_error,
                  rock_omission_px=dict(before=pre,after=post),max_rotation_deg=float(angle),
                  max_move_units=float(displacement),reasons=why)
    return result,None if why else (updated,points,train)


def export(folder, dest, solution, scale):
    """Write a new single-lens COLMAP component, in original local units, and a scaled preview."""
    from scipy.spatial.transform import Rotation
    from .holdout import camera
    from .model import glb
    from .preview import Scene, read_export, residuals
    from .web_view import export as viewer
    frames,points,train = solution
    names = sorted(frames)
    cam = views(folder,with_camera=True)
    if set(cam)!=set(frames) or len({v[2] for v in cam.values()})!=1:
        raise ValueError("Need the original single-camera component")
    colors = {}
    with (folder/"points3D.bin").open("rb") as f:
        n, = struct.unpack("<Q",f.read(8))
        for _ in range(n):
            key,_,_,_,red,green,blue,_,m = struct.unpack("<Q3d3BdQ",f.read(51))
            if key in train:
                colors[key] = (red,green,blue)
            f.seek(8*m,1)
    rgb = np.array([colors[k] for k in train],dtype="u1")
    model = dest/"model"
    model.mkdir(parents=True)
    shutil.copyfile(folder/"cameras.bin",model/"cameras.bin")
    records = {name:[] for name in names}
    photo_ids = {name:i for i,name in enumerate(names,1)}
    with (model/"points3D.bin").open("xb") as f:
        f.write(struct.pack("<Q",len(points)))
        for (key,(_,marks)),p,c in zip(train.items(),points,rgb,strict=True):
            errors = [np.linalg.norm(frames[n].project(p)-uv) for n,uv in marks.items()]
            if max(errors)>6:
                raise ValueError("Fitted track fails reprojection")
            f.write(struct.pack("<Q3d3BdQ",key,*p,*c,np.mean(errors),len(marks)))
            for name,uv in marks.items():
                f.write(struct.pack("<II",photo_ids[name],len(records[name])))
                records[name].append((*uv,key))
    with (model/"images.bin").open("xb") as f:
        f.write(struct.pack("<Q",len(names)))
        for name,idx in photo_ids.items():
            frame = frames[name]
            rot = frame.rotation
            q = np.roll(Rotation.from_matrix(rot).as_quat(),1)
            f.write(struct.pack("<I7dI",idx,*q,*(-rot@frame.centre),cam[name][2]))
            f.write(name.encode("utf8")+bytes(1)+struct.pack("<Q",len(records[name])))
            for row in records[name]:
                f.write(struct.pack("<ddQ",*row))
    reopened = views(model)
    if set(reopened)!=set(frames) or not np.array_equal(residuals(model/"points3D.bin")[0],points):
        raise ValueError("Candidate membership or points changed")
    for name,(pose,_) in reopened.items():
        r,c = camera(pose)
        if not (np.allclose(r,frames[name].rotation) and np.allclose(c,frames[name].centre)):
            raise ValueError("Candidate pose changed")
    metric = (points-frames[names[0]].centre)*scale
    glb(dest/"plate-scale.glb",metric,rgb,None,0)
    if not np.array_equal(read_export(dest/"plate-scale.glb").xyz,metric.astype("f4")):
        raise ValueError("Candidate scale export failed")
    viewer(Scene(metric,rgb),dest/"plate-scale.html","Plate scale · local metres · orientation unverified")
