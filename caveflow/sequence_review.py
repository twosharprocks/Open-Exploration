"""Report disconnected components separately. No reference geometry or metric scale."""
import argparse
from collections import Counter
import json
from pathlib import Path

import numpy as np

from .__main__ import sha, write
from .preview import Scene
from .sequence import inventory
from .storage import parse_paths
from .web_view import export


def runs(names, missing):
    spans = []
    start = None
    for i, name in enumerate(names + [None]):
        if name is not None and name in missing:
            if start is None:
                start = i
        elif start is not None:
            spans.append([names[start], names[i-1], i-start])
            start = None
    return spans


def coverage(names, groups):
    seen = Counter()
    if not names or len(names) != len(set(names)):
        raise ValueError('Expected a nonempty distinct input set')
    for group in groups:
        if not group or len(set(group)) != len(group) or set(group).difference(names):
            raise ValueError('Invalid registered camera membership')
        seen.update(group)
    largest = max(map(len, groups), default=0)
    return dict(inputs=len(names), components=len(groups), registered=len(seen),
                largest=largest, largest_fraction=largest/len(names),
                multiple=[n for n in names if seen[n] > 1],
                unregistered=runs(names, set(names).difference(seen)))


def cloud(points):
    """Preview only. Suppress weak tracks and extreme outliers without changing the model."""
    good = [p for p in points if p.track.length() >= 3 and 0 <= p.error <= 3]
    if len(good) < 3:
        return None
    xyz = np.array([p.xyz for p in good])
    rgb = np.array([p.color for p in good])
    radius = np.linalg.norm(xyz - np.median(xyz, axis=0), axis=1)
    inside = radius <= np.quantile(radius, .995)
    if inside.sum() < 3 or not np.ptp(xyz[inside], axis=0).any():
        return None
    return Scene(xyz[inside], rgb[inside], units='units')


def review(work, out, title='Underwater sequence'):
    import pycolmap
    manifest = json.loads((work/'input.json').read_bytes())
    if out.exists() or out.resolve().is_relative_to(work.resolve()):
        raise ValueError('Use a fresh report folder separate from the run')
    if json.loads((work/'mapper.json').read_bytes())['exit'] != 0:
        raise ValueError('Mapper did not complete')
    if sha(work/'pairs.txt') != manifest['pair_hash']:
        raise ValueError('Pair list changed')
    source = Path(manifest['source'])
    if out.resolve().is_relative_to(source.resolve()):
        raise ValueError('Keep the reports outside the input folder')
    if inventory(source, manifest.get('span'))['images'] != manifest['images']:
        raise ValueError('Input photos changed since reconstruction')
    names = [row['name'] for row in manifest['images']]
    models = sorted((p for p in (work/'models').iterdir() if p.is_dir() and p.name.isdigit()),
                    key=lambda p: int(p.name))
    components = []
    groups = []
    out.mkdir(parents=True)
    for path in models:
        model = pycolmap.Reconstruction(path)
        registered = {i.name for i in model.images.values() if i.has_pose}
        if not registered.issubset(names) or len(registered) != model.num_reg_images():
            raise ValueError('Model does not belong to this exposure list')
        groups.append(registered)
        pts = list(model.points3D.values())
        errors = [p.error for p in pts if p.error >= 0]
        details = dict(id=path.name, images=len(registered), points=len(pts),
                       ranges=runs(names, registered),
                       mean_track=float(model.compute_mean_track_length()),
                       median_error_px=float(np.median(errors)) if errors else None,
                       p90_error_px=float(np.quantile(errors,.9)) if errors else None,
                       hashes={p.name:sha(p) for p in sorted(path.glob('*.bin'))},
                       preview_points=0)
        scene = cloud(pts)
        if scene is not None:
            view = out/f'component-{path.name}.html'
            export(scene, view, f'{title} · {path.name} · unscaled')
            details.update(preview=view.name, preview_points=len(scene.xyz))
        components.append(details)
    summary = coverage(names, groups)
    result = dict(summary=summary, models=sorted(components,key=lambda d:-d['images']),
                  input_sha256=sha(work/'input.json'), units='arbitrary',
                  review='Inspect each component separately. No joins or scale inferred.')
    write(out/'summary.json',result)
    print(json.dumps({k:v for k,v in summary.items() if k not in ('multiple','unregistered')}))
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('work', type=Path)
    p.add_argument('out', type=Path)
    p.add_argument('--title', default='Underwater sequence')
    args = parse_paths(p, writes='', exports='out')
    review(args.work,args.out,args.title)


if __name__=='__main__':
    main()
