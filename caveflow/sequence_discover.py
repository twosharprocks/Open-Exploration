"""Find cross-camera connections missed by sparse scene-wide image retrieval."""
import argparse
from collections import defaultdict
import json
from pathlib import Path

import numpy as np

from .__main__ import sha, write
from .sequence_bridge import views
from .sequence_links import verify
from .storage import parse_paths


def retrieve(left, right):
    """Use pooled tracked descriptors for retrieval only. No spatial or timing priors."""
    import cv2
    a,b=list(left),list(right)
    if not a or not b:
        return
    bank=np.vstack([right[key][2][:192] for key in b]).astype('float32')
    owner=np.repeat(np.arange(len(b)),[len(right[key][2][:192]) for key in b])
    tree=cv2.flann_Index(bank,dict(algorithm=1,trees=4))
    for item in a:
        ix,dist=tree.knnSearch(left[item][2][:256].astype('float32'),2,params={'checks':48})
        valid=dist[:,0]<.8*dist[:,1]
        counts=np.bincount(owner[ix[valid,0]],minlength=len(b))
        for j in np.argsort(-counts,kind='stable')[:4]:
            if counts[j]<3:
                break
            yield item,b[j]


def expand(hits, left, right, radius):
    """Expand only verified image seeds within the same component pair."""
    x,y=({v:i for i,v in enumerate(names)} for names in (left,right))
    return {(a,b) for i,j in hits for a in left[max(x[i]-radius,0):x[i]+radius+1]
            for b in right[max(y[j]-radius,0):y[j]+radius+1]}


def scan(root, manifest):
    bank={}
    for p in sorted((root/'models').iterdir()):
        if p.is_dir() and p.name.isdigit():
            _,items=views(root,int(p.name),manifest)
            bank.update({(int(p.name),n):v for n,v in items.items()})
    return bank


def run(first,second,out,skip=()):
    import cv2
    cv2.setNumThreads(3)
    cv2.setRNGSeed(23)
    if out.exists() or first.resolve()==second.resolve() or any(
            out.resolve().is_relative_to(r.resolve()) for r in (first,second)):
        raise ValueError('Choose two streams and a fresh discovery folder')
    inputs=[d/'input.json' for d in (first,second)]
    streams=list(map(sha,inputs))
    manifests=[json.loads(f.read_bytes()) for f in inputs]
    left,right=[scan(root,m) for root,m in zip((first,second),manifests)]
    sizes=[m['size'] for m in manifests]
    proposals=set(retrieve(left,right))
    proposals.update((i,j) for j,i in retrieve(right,left))
    tried=set()
    results=defaultdict(list)
    def search(candidates):
        for a,b in sorted(candidates):
            key=(a[0],b[0])
            if key in skip or (a,b) in tried:
                continue
            tried.add((a,b))
            result=verify(left[a],right[b],*sizes)
            if result:
                results[key].append(result)
    search(proposals)
    out.mkdir(parents=True)
    summary=[]
    for (i,j),hits in sorted(results.items(),key=lambda item:-len(item[1])):
        if len(hits)>=2:
            a=[k for k in left if k[0]==i]
            b=[k for k in right if k[0]==j]
            seeds=[((i,r['a']),(j,r['b'])) for r in hits]
            search(expand(seeds,a,b,3))
        counts=[len({p[k] for p in hits}) for k in ('a','b')]
        rec=dict(models=[i,j],views=counts,verified=len(hits))
        summary.append(rec)
        write(out/f'{i}_{j}.json',dict(streams=streams,models=[i,j],pairs=hits,
                                      status='Photographic hypotheses only'))
        print(i,j,counts,len(hits),flush=True)
    write(out/'discovery.json',dict(streams=streams,skipped=sorted(skip),
                                    proposals=len(proposals),tested=len(tried),edges=summary))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('first','second','out'):
        p.add_argument(name,type=Path)
    p.add_argument('--skip',type=int,nargs=2,action='append',default=[])
    args=parse_paths(p,writes='',exports='out')
    run(args.first,args.second,args.out,set(map(tuple,args.skip)))


if __name__=='__main__':
    main()
