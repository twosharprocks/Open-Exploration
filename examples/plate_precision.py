"""Synthetic local scale sensitivity with the real CaveFlow triangulation checks."""
import argparse
import json
import math
from pathlib import Path

import numpy as np

from caveflow import photopoint as pp, tag_tri


def sample(rng, trials, distance, count, noise, f=7680/(2*math.pi), yaw=0):
    # Rectilinear near-axis approximation at the equator of a 7680 px panorama.
    # Cues are exact except the stated corner and dimension errors.
    lens = pp.Lens((2048,2048),1,(f,f,1024,1024))
    corners = np.array([[-1,-1,0],[1,-1,0],[1,1,0],[-1,1,0]])*.032
    a = math.radians(yaw)
    corners[:,0] *= math.cos(a)
    corners[:,2] = np.array([1,-1,-1,1])*.032*math.sin(a)
    frames = {str(i):pp.Frame(lens,np.eye(3),np.array([distance*t,0.,-distance]))
              for i,t in enumerate(np.linspace(-.25,.25,count))}
    perfect = {n:np.array([fr.project(p) for p in corners]) for n,fr in frames.items()}
    errors = []
    side = []
    for _ in range(trials):
        views = {}
        for key,points in perfect.items():
            xy = points+rng.normal(0,noise,(4,2))
            short = float(np.min(np.linalg.norm(xy-np.roll(xy,1,axis=0),axis=1)))
            side.append(short)
            if short >= 40:
                views[key] = dict(pixel=tag_tri.centre(lens,xy),corners=xy,min_side_px=short)
        if len(views)<3:
            continue
        item = dict(views=views)
        # One dimension bias per plate, shared by both axes (0.1 mm SD).
        measured = 64+rng.normal(0,.1)
        try:
            tag_tri.reconstruct(frames,item,('measured',measured,measured,.1))
        except ValueError:
            continue
        errors.append(100*(item['m_per_unit']-1))
    summary = dict(views=count,distance_m=distance,corner_sd_px=noise,yaw_deg=yaw,
                   focal_px=f,median_short_px=round(float(np.median(side)),2),
                   trials=trials,accepted=len(errors))
    if errors:
        summary['absolute_error_pct_p50_p90'] = np.percentile(np.abs(errors),[50,90]).round(4).tolist()
    return summary, errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    parser.add_argument('--trials',type=int,default=300)
    args = parser.parse_args()
    if args.output.exists() or args.trials < 1:
        parser.error("Use a fresh report path and positive trial count")
    rng = np.random.default_rng(1701)
    results = []
    f = 7680/(2*math.pi)
    for case in [(1,6,.35,f,0),(1.5,6,.35,f,0),(2,6,.35,f,0),(1,3,.35,f,0),
                 (1,6,.75,f,0),(1.5,6,.75,f,0),(1.5,6,.35,f,35),(1.5,6,.35,3300,0)]:
        stats, errors = sample(rng,args.trials,*case)
        print(stats,flush=True)
        results.append(dict(stats=stats,errors_pct=errors))
    with args.output.open('x',encoding='utf8') as h:
        json.dump(dict(seed=1701,synthetic=True,results=results),h,indent=2,allow_nan=False)


if __name__ == '__main__':
    main()
