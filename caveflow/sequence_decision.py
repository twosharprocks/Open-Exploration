"""Review a local adjustment against a repeat split and a withheld photo span."""
import argparse
import json
from pathlib import Path

from .__main__ import sha, write
from .sequence_bundle import gate
from .sequence_review import cloud
from .storage import parse_paths
from .web_view import export


def decide(main, repeat, span):
    """Never average away a regression or compare different camera solutions."""
    for key in ('models','streams','source_hashes','links','anchor','min_views','refine','polish','steps'):
        if main[key] != repeat[key] or main[key] != span[key]:
            raise ValueError(f'Mismatched experiment setting {key}')
    if (main['seed']==repeat['seed'] or main['tests']==repeat['tests'] or
            main['hold_span'] or repeat['hold_span'] or not span['hold_span']):
        raise ValueError('Provide distinct split trials and a held-out interval')
    reasons = []
    if main['min_views'] < 2:
        reasons.append('Require repeat observations from both cameras')
    for label, data in zip(('main','repeat','span'),(main,repeat,span)):
        failures = set(gate(data['before'],data['after'])) | set(data['reasons'])
        if data['result']['termination']!='CONVERGENCE':
            failures.add('Solver did not converge')
        if data['status'] != 'candidate' or not data.get('output_hashes'):
            failures.add('No eligible candidate')
        reasons.extend(f'{label} / {reason}' for reason in sorted(failures))
    return reasons


def review(main, repeat, span, out):
    import pycolmap as pc
    paths = (main, repeat, span)
    if out.exists() or any(out.resolve().is_relative_to(p.resolve()) for p in paths):
        raise ValueError('Use a new review folder outside all trials')
    reports = [json.loads((p/'report.json').read_bytes()) for p in paths]
    reasons = decide(*reports)
    for folder,d in zip(paths,reports):
        if d.get('output_hashes'):
            hashes = {p.name: sha(p) for p in (folder/'model').glob('*.bin')}
            if hashes != d['output_hashes']:
                raise ValueError('Candidate model changed')
    status = 'hold' if reasons else 'passed-local-checks'
    record = dict(status=status, reasons=reasons,
                  trials=[sha(p/'report.json') for p in paths],
                  summary=[dict(tests=len(d['tests']),before=d['before']['overall'],
                                after=d['after']['overall']) for d in reports])
    out.mkdir(parents=True)
    if reports[0].get('output_hashes'):
        rec = pc.Reconstruction(main/'model')
        scene = cloud(list(rec.points3D.values()))
        if scene is not None:
            page = out/'preview.html'
            export(scene, page, f'Local bundle • {status} • unscaled')
            record.update(preview_sha256=sha(page),preview_points=len(scene.xyz),
                          full_points=rec.num_points3D(),images=rec.num_reg_images())
    write(out/'decision.json',record)
    print(status,reasons)
    return record


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('main','repeat','span','out'):
        p.add_argument(name,type=Path)
    review(**vars(parse_paths(p,writes='',exports='out')))


if __name__ == '__main__':
    main()
