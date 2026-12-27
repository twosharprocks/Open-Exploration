"""Read-only trajectory screening from ordered poses with an optional second solution."""
import argparse
import csv
import json
import re
from pathlib import Path

import numpy as np

from .sequence_comparison import _rotations, compare, thirds


def _nearest(matrix):
    u, _, vt = np.linalg.svd(matrix)
    u[:, -1] *= np.linalg.det(u @ vt)
    return u @ vt


def _angles(matrices):
    return np.degrees(np.arccos(np.clip((matrices.trace(axis1=1, axis2=2)-1)/2, -1, 1)))


def _axes(rotations):
    # Robust rotation consensus. An isolated mistracked cluster should not steer the frame.
    r = _nearest(np.median(rotations, axis=0))
    for _ in range(4):
        a = _angles(rotations @ r.T)
        r = _nearest(rotations[a <= max(1., 2.5 * np.median(a))].mean(0))
    return r


def scan(rows, angle_limit=5., step_factor=3.):
    """Rows contain stream, photo, time, x, rx and optionally y, ry.

    Centres use arbitrary consistent units per reconstruction. Orientations map
    camera to world. A discrepancy does not assign fault or approve a join.
    """
    if not np.isfinite([angle_limit,step_factor]).all() or not 0 < angle_limit < 180 or step_factor <= 1:
        raise ValueError("Invalid review thresholds")
    n = len(rows)
    if n < 3:
        raise ValueError("Need at least three poses")
    names = [r['photo'] for r in rows]
    if len(set(names)) != n or any(not isinstance(k,str) or not k for k in names):
        raise ValueError("Require unique photo keys")
    streams = [r['stream'] for r in rows]
    order = [r['time'] for r in rows]
    if len(set(zip(streams,order))) != n:
        raise ValueError("Duplicate acquisition order within a stream")
    if len({r.get('identity') or r['photo'] for r in rows}) != n:
        raise ValueError("Duplicate exposure")
    paired = any('y' in r or 'ry' in r for r in rows)
    if paired and not all('y' in r and 'ry' in r for r in rows):
        raise ValueError("Missing comparison pose")
    def poses(key):
        x = np.array([r[key] for r in rows],float)
        if x.shape != (n,3) or not np.isfinite(x).all():
            raise ValueError("Expected finite XYZ camera centres")
        return x, _rotations([r['r'+key] for r in rows],n)
    x,c = poses('x')
    if paired:
        y,d = poses('y')
        relative = d @ c.transpose(0,2,1)
        angle = _angles(relative @ _axes(relative).T)
    else:
        angle = np.zeros(n)
    results = [dict(photo=k,stream=streams[i],angle_deg=float(angle[i]) if paired else None,
                    ratio=None,turn_deg=None,reasons=[]) for i,k in enumerate(names)]
    if paired:
        for i in np.flatnonzero(angle > angle_limit):
            results[i]['reasons'].append('orientation')
    for stream in sorted(set(streams)):
        ix = np.array(sorted((i for i,s in enumerate(streams) if s == stream),key=order.__getitem__))
        if len(ix) < 2:
            results[ix[0]]['reasons'].append('isolated')
            continue
        stride = np.linalg.norm(np.diff(x[ix],axis=0),axis=1)
        turns = _angles(c[ix[1:]] @ c[ix[:-1]].transpose(0,2,1))
        other = np.linalg.norm(np.diff(y[ix],axis=0),axis=1) if paired else np.ones_like(stride)
        positive = (stride > 0) & (other > 0)
        ratios = np.divide(stride,other,out=np.zeros_like(stride),where=positive)
        if positive.any():
            ratios /= np.median(ratios[positive])
        for j,i in enumerate(ix):
            row = results[i]
            if j == 0:
                continue
            if paired and j >= 5 and positive[j-5:j].all():
                rate = float(np.median(ratios[j-5:j]))
                row['five_step_ratio'] = rate
                if rate < .75 or rate > 1.25:
                    row['reasons'].append('compressed run' if rate < 1 else 'extended run')
            row['turn_deg'] = float(turns[j-1])
            q = float(ratios[j-1])
            if not positive[j-1]:
                row['reasons'].append('stationary step')
            else:
                row['ratio'] = q
                if q > step_factor or q < 1/step_factor:
                    row['reasons'].append(('short' if q < 1 else 'long')+' relative step')
            if not paired and turns[j-1] > max(45., 4*np.median(turns)):
                row['reasons'].append('sharp turn')
    summary = {}
    if paired:
        try:
            early,late,_ = thirds(streams,order,names)
            for name,i,j in [('forward',early,late),('reverse',late,early)]:
                z = compare(x,y,c,d,i,j)
                summary[name] = dict(fit=len(i),test=len(j),scale=z['scale'],weak=z['weak'],
                                     median=float(np.median(z['percent'])),p90=float(np.percentile(z['percent'],90)),
                                     angle=float(np.median(z['degrees'])))
                for index,err in zip(j,z['percent']):
                    results[index]['held_percent'] = float(err)
                    if err > 5 and not z['weak']:
                        results[index]['reasons'].append('held position')
            summary['scale_change'] = 100*(summary['forward']['scale']/summary['reverse']['scale']-1)
            summary['review_scale'] = abs(summary['scale_change']) > 2
        except ValueError as e:
            summary['insufficient'] = str(e)
    results = [results[i] for i in sorted(range(n),key=lambda i:(streams[i],order[i]))]
    return dict(paired=paired,summary=summary,rows=results,angle_limit=angle_limit,
                step_factor=step_factor,flagged=sum(bool(r['reasons']) for r in results))


def load(path):
    """Read CSV or an images.bin directory. Use the relative photo path as join key."""
    path = Path(path)
    if path.is_dir():
        from .holdout import camera
        from .selection import views
        data = views(path)
        rows = []
        for i,name in enumerate(sorted(data,key=lambda t: re.sub(r'\d+',lambda m:m[0].zfill(24),t))):
            r,x = camera(data[name][0])
            rows.append(dict(photo=name,stream=Path(name).parent.as_posix(),time=i,x=x,rx=r.T))
    else:
        with path.open(encoding='utf-8-sig',newline='') as f:
            table = csv.DictReader(f)
            rows = []
            for i,v in enumerate(table):
                photo = v.get('photo') or v.get('photo_under_input')
                if not photo:
                    raise ValueError("CSV needs photo or photo_under_input")
                fields = ('x','y','z') if 'x' in v else ('east','north','up')
                try:
                    rows.append(dict(photo=photo,stream=v.get('stream') or Path(photo).parent.as_posix(),
                                     time=i,x=[float(v[k]) for k in fields],
                                     rx=[[float(v[f'r{j}{k}']) for k in range(3)] for j in range(3)]))
                except (KeyError, TypeError, ValueError) as exc:
                    raise ValueError(f"Check centre and rotation columns on CSV row {i+2}") from exc
    if len({r['photo'] for r in rows}) != len(rows):
        raise ValueError("Duplicate photo keys in "+path.name)
    return rows


def analyse(first,second=None):
    a = load(first)
    if not second:
        result = scan(a)
        result['unmatched'] = [0,0]
        return result
    b = {r['photo']:r for r in load(second)}
    joined = [dict(r,y=b[r['photo']]['x'],ry=b[r['photo']]['rx']) for r in a if r['photo'] in b]
    if len(joined) < 3:
        raise ValueError("Need three or more matching full photo keys")
    result = scan(joined)
    result['unmatched'] = [len(a)-len(joined),len(b)-len(joined)]
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('first',type=Path)
    p.add_argument('report',type=Path)
    p.add_argument('--second',type=Path)
    args = p.parse_args()
    result = analyse(args.first,args.second)
    with args.report.open('x',encoding='utf8') as f:
        json.dump(result,f,allow_nan=False,indent=2)


if __name__ == '__main__':
    main()
