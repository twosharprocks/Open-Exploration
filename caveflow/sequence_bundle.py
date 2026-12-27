"""Local two-camera bundle adjustment with independent, withheld rock tracks."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

import numpy as np

from .__main__ import sha, write
from .drift import grouped_ids
from .sequence import order
from .sequence_check import fit
from .storage import parse_paths


def one_to_one(rows):
    """Repeated observations are one constraint. Reject ambiguous identities."""
    pairs = sorted(set(rows))
    left, right = (Counter(p[k] for p in pairs) for k in (0, 1))
    return [(i, j) for i, j in pairs if left[i] == right[j] == 1]


def split(rows, seed):
    """Hold out whole pairs, stratified by first-camera position along the overlap."""
    pairs = one_to_one((i, j) for _, i, j in rows)
    first = {}
    for name, i, j in sorted(rows, key=lambda x: order(x[0])):
        first.setdefault((i, j), name)
    key = lambda p: (order(first[p]), p)
    train, test = [], []
    for k, group in enumerate(np.array_split(sorted(pairs, key=key), 3)):
        if len(group) < 20:
            raise ValueError('Need at least 60 unambiguous paired tracks')
        ranked = sorted([tuple(map(int, pair)) for pair in group],
                        key=lambda p: hashlib.sha256(f'{seed}/{p}'.encode()).digest())
        n = len(group) // 4
        test.extend((k, i, j) for i, j in ranked[:n])
        train.extend(ranked[n:])
    return train, test, first


def families(rec):
    """Treat repeated SIFT orientations and their transitive track aliases as one."""
    return grouped_ids((pid, el.image_id, *rec.images[el.image_id].points2D[el.point2D_idx].xy)
                       for pid, pt in rec.points3D.items() for el in pt.track.elements)


def representatives(rows, groups, min_views=1):
    """Retain one real correspondence for each unambiguous pair of families."""
    best = {}
    seen = {}
    for name, i, j, *partner in sorted(rows, key=lambda row: (order(row[0]), row[1:])):
        key = groups[0][i], groups[1][j]
        a,b = seen.setdefault(key, (set(), set()))
        a.add(name)
        b.add(partner[0] if partner else None)
        best.setdefault(key, (name, i, j))
    best = {k:v for k,v in best.items() if all(len(names)>=min_views for names in seen[k])}
    return [best[p] for p in one_to_one(best)]


def span_split(rows, rec, family, span):
    """Withhold all cross-camera constraints touching a contiguous query interval."""
    names = sorted((im.name for im in rec.images.values() if im.has_pose), key=order)
    left, right = [names.index(x) for x in span]
    if right < left:
        raise ValueError('Reversed holdout interval')
    block = set(names[left:right+1])
    withheld = {family[p.point3D_id] for im in rec.images.values() if im.name in block
                for p in im.points2D if p.has_point3D()}
    train, test, first = [], [], {}
    for name, i, j in sorted(rows, key=lambda row: order(row[0])):
        first[i,j] = name
        (test if family[i] in withheld else train).append((i, j))
    if min(len(train),len(test)) < 30 or len({first[p] for p in train}) < 6:
        raise ValueError('Insufficient tracks outside or within withheld span')
    return train, [(k,int(i),int(j)) for k, group in enumerate(np.array_split(test,3))
                   for i,j in group], first


def linked(a, b, links):
    from scipy.spatial import cKDTree

    def index(rec, names):
        result = {}
        for im in rec.images.values():
            if not im.has_pose or im.name not in names:
                continue
            pts = [(p.xy.copy(), p.point3D_id) for p in im.points2D if p.has_point3D()
                   and rec.points3D[p.point3D_id].track.length() >= 3
                   and 0 <= rec.points3D[p.point3D_id].error <= 3]
            if pts:
                result[im.name] = cKDTree([p[0] for p in pts]), [p[1] for p in pts]
        return result

    x, y = [index(r, {p[k] for p in links}) for r, k in [(a, 'a'), (b, 'b')]]
    rows = []
    for p in links:
        if p['a'] not in x or p['b'] not in y:
            continue
        u, v = x[p['a']], y[p['b']]
        uv = np.asarray(p['pixels'])
        da, ia = u[0].query(uv[:, :2])
        db, ib = v[0].query(uv[:, 2:])
        for n in np.flatnonzero((da < .02) & (db < .02)):
            rows.append((p['a'], u[1][ia[n]], v[1][ib[n]], p['b']))
    if min(len({row[i] for row in rows}) for i in (0, 3)) < 6:
        raise ValueError('Insufficient overlapping views')
    return rows


def observations(rec, pid, ids):
    return [(ids[e.image_id], e.point2D_idx) for e in rec.points3D[pid].track.elements]


def align(pc, a, b, pairs):
    x, y = [np.stack([rec.points3D[p[k]].xyz for p in pairs])
            for k, rec in enumerate((a, b))]
    depth = np.median([np.linalg.norm(b.points3D[j].xyz -
                       b.images[b.points3D[j].track.elements[0].image_id].projection_center())
                       for _, j in pairs])
    if not np.isfinite(depth) or depth <= 0:
        raise ValueError('Invalid range')
    # Permit a coarse initialisation for long overlaps, before robust pixel adjustment.
    for limit in (.025, .05, .1, .2):
        sol = fit(x, y, limit * depth)
        if sol is not None:
            break
    if sol is None:
        raise ValueError('No supported initial alignment')
    r, s, t, n = sol
    if not np.isfinite(s) or s <= 0 or np.linalg.matrix_rank(y - y.mean(0)) < 2:
        raise ValueError('Degenerate alignment')
    a.transform(pc.Sim3d(s, pc.Rotation3d(r.T), t))
    return dict(scale=s, rotation=r.T.tolist(), translation=t.tolist(),
                tolerance_fraction=limit, inliers=n)


def assemble(pc, sources, train, tests, seed, groups):
    """Copy observations to distinct namespaces. Only training ties share a point."""
    rec = pc.Reconstruction()
    ids = [{}, {}]
    skip = [set(), set()]
    checks = [[], []]
    for k, src in enumerate(sources):
        if len(src.cameras) != 1 or len(src.rigs) != 1:
            raise ValueError('Expected one independent camera per component')
        camera = next(iter(src.cameras.values()))
        if camera.model_name != 'RADIAL':
            raise ValueError('Expected a RADIAL sequence camera')
        cam = pc.Camera(camera_id=k+1, model=camera.model, width=camera.width,
                        height=camera.height, params=camera.params.copy())
        rec.add_camera_with_trivial_rig(cam)
        for old in sorted(src.reg_image_ids()):
            im = src.images[old]
            iid = rec.num_images()+1
            ids[k][old] = iid
            new = pc.Image(name=('A/' if not k else 'B/') + im.name, image_id=iid,
                           camera_id=k+1, keypoints=np.array([p.xy for p in im.points2D]))
            rec.add_image_with_trivial_frame(new, im.cam_from_world())
        skip[k].update(p[k] for p in train)
        skip[k].update(p[k+1] for p in tests)
        # Guard independent within-camera tracks as well as the cross-camera test pairs.
        family = groups[k]
        used = {family[i] for i in skip[k]}
        eligible = [pid for pid, pt in src.points3D.items()
                    if pt.track.length() >= 4 and family[pid] not in used and 0 <= pt.error <= 3]
        sample = sorted(eligible, key=lambda i: hashlib.sha256(f'{seed}/{k}/{i}'.encode()).digest())
        distinct = {}
        for pid in sample:
            distinct.setdefault(family[pid], pid)
        guards = list(distinct.values())[:min(800, len(distinct)//10)]
        if len(guards) < 30:
            raise ValueError('Insufficient independent within-camera controls')
        used.update(family[i] for i in guards)
        skip[k].update(i for i, group in family.items() if group in used)
        checks[k] = [(i, observations(src, i, ids[k])) for i in guards]

    def add(xyz, obs, color):
        track = pc.Track([pc.TrackElement(i, j) for i, j in obs])
        return rec.add_point3D(xyz, track, color)

    for k, src in enumerate(sources):
        for pid in sorted(src.points3D):
            if pid not in skip[k]:
                pt = src.points3D[pid]
                add(pt.xyz, observations(src, pid, ids[k]), pt.color)
    shared = []
    for i, j in train:
        u, v = sources[0].points3D[i], sources[1].points3D[j]
        obs = observations(sources[0], i, ids[0]) + observations(sources[1], j, ids[1])
        shared.append(add((u.xyz+v.xyz)/2, obs, u.color))
    pairs = [(k, observations(sources[0], i, ids[0]), observations(sources[1], j, ids[1]))
             for k, i, j in tests]
    if min(im.num_points3D for im in rec.images.values()) < 12:
        raise ValueError('Too few training observations in a camera')
    return rec, pairs, checks, shared


def solve(pc, rec, refine, steps, anchor, polish=False):
    conf = pc.BundleAdjustmentConfig()
    for iid in sorted(rec.reg_image_ids()):
        conf.add_image(iid)
    if anchor:
        camera = 1 if anchor == 'A' else 2
        conf.set_constant_cam_intrinsics(camera)
        for im in rec.images.values():
            if im.camera_id == camera:
                conf.set_constant_rig_from_world_pose(im.frame_id)
    else:
        conf.fix_gauge(pc.BundleAdjustmentGauge.TWO_CAMS_FROM_WORLD)
    opt = pc.BundleAdjustmentOptions()
    opt.refine_focal_length = opt.refine_extra_params = refine
    opt.refine_principal_point = False
    opt.print_summary = False
    opt.ceres.use_gpu = False
    opt.ceres.loss_function_type = pc.LossFunctionType.CAUCHY if polish else pc.LossFunctionType.HUBER
    opt.ceres.loss_function_scale = 2. if polish else 3.
    opt.ceres.max_num_images_direct_sparse_cpu_solver = rec.num_images()+1
    solver = opt.ceres.solver_options
    solver.initial_trust_region_radius = 1e7
    solver.num_threads = 6
    solver.max_num_iterations = steps
    solver.function_tolerance = 1e-7
    ba = pc.create_default_bundle_adjuster(opt, conf, rec)
    result = ba.solve()
    if not result.is_solution_usable():
        raise ValueError(result.brief_report())
    rec.update_point_3d_errors()
    return dict(termination=result.termination_type.name, summary=result.brief_report())


def geometry(rec):
    return {i: (im.cam_from_world().matrix(), im.projection_center(), im.camera)
            for i, im in rec.images.items()}


def ray_fit(obs, geo, rec):
    """Intersect independent rays without using an existing 3D coordinate."""
    rays, centres = [], []
    for i, j in obs:
        pose, centre, camera = geo[i]
        uv = camera.cam_from_img(rec.images[i].points2D[j].xy)
        if uv is None:
            raise ValueError('Non-invertible camera')
        ray = pose[:, :3].T @ np.r_[uv, 1.]
        rays.append(ray / np.linalg.norm(ray))
        centres.append(centre)
    a = np.eye(3) - np.einsum('ni,nj->nij', rays, rays)
    return np.linalg.solve(a.sum(0), np.einsum('nij,nj->i', a, centres))


def pixel_error(x, obs, geo, rec, invalid=None):
    residuals = []
    for i, j in obs:
        pose, _, camera = geo[i]
        pred = camera.img_from_cam(pose[:, :3] @ x + pose[:, 3])
        if pred is None or not np.isfinite(pred).all():
            if invalid is None:
                raise ValueError('Unprojectable within-camera control')
            # A bad initial alignment can put a point behind the opposite camera.
            # Retain a penalty and count every failure, including before adjustment.
            invalid.append(i)
            residuals.append(1e6)
            continue
        residuals.append(np.linalg.norm(pred - rec.images[i].points2D[j].xy))
    return float(np.median(residuals))


def stats(values):
    if not len(values) or not np.isfinite(values).all():
        raise ValueError('Missing or non-finite validation residual')
    return dict(n=len(values), median=float(np.median(values)), p90=float(np.quantile(values,.9)))


def measure(rec, pairs, guards):
    geo = geometry(rec)
    rows = []
    invalid = []
    for k, a, b in pairs:
        x, y = [ray_fit(obs, geo, rec) for obs in (a, b)]
        depth = np.median([np.linalg.norm(y-geo[i][1]) for i, _ in b])
        fraction = np.linalg.norm(x-y)/depth
        px = (pixel_error(x, b, geo, rec, invalid)+pixel_error(y, a, geo, rec, invalid))/2
        rows.append((k, float(fraction), px))
    def describe(data):
        return dict(relative=stats([r[1] for r in data]), pixels=stats([r[2] for r in data]))
    control = []
    for group in guards:
        errors = []
        for _, obs in group:
            ordered = sorted(obs)
            x = ray_fit(ordered[:-1], geo, rec)
            errors.append(pixel_error(x, ordered[-1:], geo, rec))
        control.append(stats(errors))
    return dict(overall=describe(rows), invalid=len(invalid), thirds=[describe([r for r in rows if r[0]==k])
                                              for k in range(3)], controls_px=control,
                lenses=[rec.cameras[k].params.tolist() for k in (1, 2)], residuals=rows)


def gate(before, after):
    reasons = []
    if after.get('invalid', 0):
        reasons.append('Unprojectable cross-camera checks')
    # Never allow a large initial error to disguise a poor absolute result.
    for key, limits in [('relative', (.025, .05)), ('pixels', (10., 25.))]:
        for metric, cap in zip(('median','p90'), limits):
            if after['overall'][key][metric] > cap:
                reasons.append(f'Excessive {key} {metric}')
    for key in ('relative', 'pixels'):
        for metric in ('median', 'p90'):
            if after['overall'][key][metric] > .95*before['overall'][key][metric]:
                reasons.append(f'Insufficient {key} {metric} improvement')
        for n, (b, a) in enumerate(zip(before['thirds'], after['thirds'])):
            if a[key]['median'] > b[key]['median']*1.05:
                reasons.append(f'Local regression {n+1} {key}')
    for n, (b, a) in enumerate(zip(before['controls_px'], after['controls_px'])):
        if any(a[m] > 1.05*b[m] for m in ('median','p90')):
            reasons.append(f'Within-camera regression {"AB"[n]}')
    return reasons


def run(first, second, links, out, models, seed=23, steps=60, refine=False, polish=False,
        hold_span=None, anchor=None, min_views=1):
    import pycolmap as pc
    roots = [p.resolve() for p in (first,second)]
    if (roots[0] == roots[1] or out.exists() or any(out.resolve().is_relative_to(p) for p in roots)
            or len(models)!=2 or min(models)<0 or not 1<=steps<=200):
        raise ValueError('Use two distinct runs, valid model IDs and a fresh destination')
    data = json.loads(links.read_bytes())
    if 'models' in data and list(models) != data['models']:
        raise ValueError('Tracked links belong to other components')
    if data['streams'] != [sha(p/'input.json') for p in roots]:
        raise ValueError('Incorrect link provenance or camera order')
    paths = [p/'models'/str(k) for p,k in zip(roots,models)]
    def digest():
        return [{f.name:sha(f) for f in sorted(path.glob('*.bin'))} for path in paths]
    hashes = digest()
    if any(not h for h in hashes) or any(json.loads((p/'mapper.json').read_bytes())['exit'] for p in roots):
        raise ValueError('Incomplete COLMAP run')
    sources = [pc.Reconstruction(path) for path in paths]
    groups = [families(src) for src in sources]
    rows = representatives(linked(*sources, data['pairs']), groups, min_views)
    if hold_span:
        train, test, first_seen = span_split(rows, sources[0], groups[0], hold_span)
    else:
        train, test, first_seen = split(rows, seed)
    initial = align(pc, *sources, train)
    rec, pairs, guards, shared = assemble(pc, sources, train, test, seed, groups)
    print('Cameras, training ties, withheld pairs', rec.num_images(), len(train), len(test), flush=True)
    before = measure(rec, pairs, guards)
    result = solve(pc, rec, refine, steps, anchor)
    if polish and result['termination'] == 'CONVERGENCE':
        result = dict(**solve(pc, rec, refine, steps, anchor, True), initial_solve=result)
    after = measure(rec, pairs, guards)
    reasons = gate(before, after)
    if result['termination'] != 'CONVERGENCE':
        reasons.append('Solver did not converge')
    print(result, before['overall'], after['overall'], reasons, flush=True)
    if hashes != digest():
        raise ValueError('Model changed during adjustment')
    report = dict(models=models, streams=data['streams'], links=sha(links), source_hashes=hashes,
                  seed=seed, steps=steps, refine=refine, polish=polish, images=rec.num_images(),
                  train=train, shared_ids=shared, tests=test, hold_span=hold_span, min_views=min_views,
                  test_images=[first_seen[i,j] for _,i,j in test],
                  guard_ids=[[p for p,_ in group] for group in guards],
                  initial=initial, before=before, after=after, result=result, anchor=anchor,
                  status='rejected' if reasons else 'candidate', reasons=reasons,
                  units='Arbitrary. Relative errors use Camera B range. No reference model.')
    out.mkdir(parents=True)
    if not reasons:
        if anchor == 'A':
            rec.transform(pc.Sim3d(initial['scale'], pc.Rotation3d(np.array(initial['rotation'])),
                                   np.array(initial['translation'])).inverse())
        dst = out/'model'
        dst.mkdir()
        rec.write_binary(dst)
        restored = pc.Reconstruction(dst)
        if restored.num_reg_images()!=rec.num_images() or restored.num_points3D()!=rec.num_points3D():
            raise ValueError('Inconsistent output')
        report['output_hashes'] = {f.name:sha(f) for f in dst.glob('*.bin')}
    write(out/'report.json',report)
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('first','second','links','out'):
        p.add_argument(name, type=Path)
    p.add_argument('--models', nargs=2, type=int, required=True)
    p.add_argument('--seed', type=int, default=23)
    p.add_argument('--hold-span', nargs=2, metavar=('FIRST','LAST'),
                   help='Withhold cross-camera tracks touching this inclusive range of A photos')
    p.add_argument('--steps', type=int, default=60)
    p.add_argument('--min-views', type=int, choices=range(1,6), default=1,
                   help='Minimum distinct photographs per camera supporting each tie')
    p.add_argument('--anchor', choices=('A','B'), help='Hold one stream’s poses and lens calibration fixed')
    p.add_argument('--refine', action='store_true', help='Also refine focal length and radial distortion')
    p.add_argument('--polish', action='store_true', help='Follow Huber with a Cauchy loss on training data')
    run(**vars(parse_paths(p)))


if __name__ == '__main__':
    main()
