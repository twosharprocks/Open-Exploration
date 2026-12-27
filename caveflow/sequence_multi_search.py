"""Check every available fixed photograph against a short disputed interval."""
import argparse
from pathlib import Path

from .__main__ import sha, write
from .sequence_bridge import views
from .sequence_links import verify
from .sequence_multi import orient, read
from .storage import parse_paths


def search(recipe,out,span):
    import cv2
    cv2.setNumThreads(4)
    cv2.setRNGSeed(23)
    spec=read(recipe)
    roots={k:Path(p) for k,p in spec['streams'].items()}
    if out.exists() or any(out.resolve().is_relative_to(p.resolve()) for p in
                           [*roots.values(),Path(spec['assembly'])]):
        raise ValueError('Use a separate new folder')
    label=spec['moving']
    a=roots[label]
    meta=read(a/'input.json')
    names,source=views(a,spec['model'],meta)
    first,last=[names.index(n) for n in span]
    if not 0<=last-first<60:
        raise ValueError('Choose one to sixty registered frames in forward order')
    selected=names[first:last+1]
    out.mkdir(parents=True)
    for n,item in enumerate(spec['links']):
        b=roots[item['stream']]
        ref=read(b/'input.json')
        other,bank=views(b,item['model'],ref)
        streams=[sha(p/'input.json') for p in (a,b)]
        seed=Path(item['file'])
        prior=read(seed)
        orient(prior,streams[0],spec['model'],streams[1],item['model'],item['stream'])
        flip=prior['streams']!=streams
        key=('b','a') if flip else ('a','b')
        pairs=list(prior['pairs'])
        seen={(p[key[0]],p[key[1]]) for p in pairs}
        tested=0
        extras=[]
        degenerate=[]
        for i in selected:
            if i not in source:
                continue
            for j in other:
                if j not in bank or (i,j) in seen:
                    continue
                tested+=1
                try:
                    r=(verify(bank[j],source[i],ref['size'],meta['size']) if flip else
                       verify(source[i],bank[j],meta['size'],ref['size']))
                except cv2.error as error:
                    if '!model.empty()' not in str(error) or 'SampsonError' not in str(error):
                        raise
                    degenerate.append((i,j))
                    continue
                if r:
                    pairs.append(r)
                    extras.append((i,j))
        target=out/f'route-{n}.json'
        write(target,dict(streams=prior['streams'],models=prior['models'],seed=sha(seed),
              selected=selected,skipped_source=sorted(set(selected)-set(source)),
              skipped_partner=sorted(set(other)-set(bank)),tested=tested,degenerate=degenerate,
              added=extras,pairs=pairs))
        print(n,tested,len(extras),sorted({i for i,j in extras}),flush=True)
        item['file']=str(target.resolve())
    write(out/'expanded.json',spec)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('recipe',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('--span',nargs=2,required=True)
    search(**vars(parse_paths(p,writes='',exports='out')))


if __name__=='__main__':
    main()
