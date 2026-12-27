"""Batch component discovery, edge validation and conservative sparse assembly."""
import argparse
from itertools import combinations
from pathlib import Path
import re
import shutil

from . import sequence_discover, sequence_edge, sequence_view
from .__main__ import sha, write
from .sequence_network import read, fingerprints, eligible, assemble
from .storage import parse_paths


def endpoints(record):
    return list(zip(record['streams'],record['models']))


def support(record):
    return min(len({row[k] for row in record['pairs']}) for k in ('a','b'))


def select_roots(occupied, candidates):
    """Prefer wider, disjoint adjustments. Never replace a reviewed group."""
    used=set(occupied)
    for name,report in sorted(candidates,key=lambda p:(-p[1].get('rocks',0),str(p[0]))):
        keys=endpoints(report)
        if report['status']=='adjusted' and not used.intersection(keys) and eligible(report):
            yield name,report
            used.update(keys)


def run(recipe,work,out,replay=False):
    spec=read(recipe)
    roots=spec.get('roots',[])
    source={label:Path(p).resolve() for label,p in spec['streams'].items()}
    if len(source)<2 or any(not re.fullmatch('[a-zA-Z0-9_-]+',s) for s in source):
        raise ValueError('Use two or more uniquely named streams')
    streams={sha(p/'input.json'):p for p in source.values()}
    if len(streams)!=len(source):
        raise ValueError('Repeated stream')
    for folder in [work,out]:
        if (folder.exists() or any(folder.resolve().is_relative_to(p) for p in source.values())
                or folder.resolve().is_relative_to((work if folder==out else out).resolve())):
            raise ValueError('Select separate fresh work and output folders')
        parent=next(p for p in folder.parents if p.exists())
        if shutil.disk_usage(parent).free < 50*2**30:
            raise ValueError('Less than 50 GiB workspace reserve')
    work.mkdir(parents=True)
    out.mkdir(parents=True)
    def paths(record):
        return [streams[s] for s in record['streams']]
    proposals=[]
    if replay:
        proposals=[Path(p) for p in spec['bridges']]
    else:
        for number,((a,x),(b,y)) in enumerate(combinations(source.items(),2)):
            folder=work/'matches'/str(number) / f'{a}-{b}'
            sequence_discover.run(x,y,folder)
            proposals.extend(sorted(folder.glob('[0-9]*_[0-9]*.json')))
    index={}
    for path in proposals:
        data=read(path)
        paths(data)
        index[sha(path)]=(path,data)
    # Reuse only evidence tied to the exact link file and both current binary sets.
    cache={}
    if replay:
        for path in spec['trials']:
            folder=Path(path)
            data=read(folder/'edge.json')
            if data['links'] not in index:
                raise ValueError('Missing cached link observations')
            cache.setdefault(data['links'],[]).append((folder,data))
    checked=[]
    audit=[]
    occupied=set()
    views={}
    def register(item):
        base=Path(item['path'])
        report=read(base/('report.json' if 'decision' in item else 'edge.json'))
        for side,key in zip('AB',endpoints(report)):
            if key in occupied:
                raise ValueError('A root component has two owners')
            occupied.add(key)
            if side in item.get('views',{}):
                views[key]=Path(item['views'][side])
    for item in roots:
        register(item)
    ranked=sorted(index.items(),key=lambda x:-len(x[1][1]['pairs']))
    def validate(n,digest,data,files,anchor=None,fixed=None):
        current=[fingerprints(p/'models'/str(i)) for p,i in zip(files,data['models'])]
        if fixed:
            current[int(anchor=='B')]=fingerprints(fixed)
        if replay:
            trials=[(p,t) for p,t in cache.get(digest,[]) if t['hashes']==current
                    and t['anchor']==anchor and endpoints(t)==endpoints(data)]
        else:
            path=work/'checks'/f'{n}-{anchor or "both"}'
            trials=[(path,sequence_edge.run(*files,index[digest][0],path,anchor,fixed))]
        for p,t in trials:
            checked.append((p,t))
        return len(trials)
    for n,(digest,(path,data)) in enumerate(ranked):
        strength=support(data)
        audit.append(dict(links=digest,streams=data['streams'],models=data['models'],
                          min_views=strength,pairs=len(data['pairs']),checks=0))
        if digest in spec.get('holds',{}):
            audit[-1]['hold']=spec['holds'][digest]
            continue
        if strength<6:
            continue
        if not occupied.intersection(endpoints(data)):
            audit[-1]['checks']+=validate(n,digest,data,paths(data))
    for folder,data in select_roots(occupied,checked):
        item=dict(title=f'Group {len(roots)+1}',path=str(folder),views={})
        for side in 'AB':
            target=work/'views'/f'{len(roots)}-{side}'
            sequence_view.extract(folder,side,target)
            item['views'][side]=str(target)
        roots.append(item)
        register(item)
    # Check again in the adjusted frame. Old raw-to-raw fits cannot place a new neighbour.
    for n,(digest,(path,data)) in enumerate(ranked):
        keys=endpoints(data)
        if 'hold' in audit[n] or audit[n]['min_views']<6 or len(occupied.intersection(keys))!=1:
            continue
        k=int(keys[1] in occupied)
        if keys[k] in views:
            audit[n]['checks']+=validate(n,digest,data,paths(data),'AB'[k],views[keys[k]])
    # A clean pair can start a group without requiring any nonlinear correction.
    for folder,data in sorted(checked,key=lambda pair:-pair[1].get('rocks',0)):
        if (data['status']=='similarity' and eligible(data)
                and not occupied.intersection(endpoints(data))):
            item=dict(title=f'Group {len(roots)+1}',path=str(folder),views={})
            roots.append(item)
            register(item)
    plan=dict(streams={label:str(p) for label,p in source.items()},roots=roots,
              edges=[str(p) for p,_ in checked])
    write(work/'plan.json',plan)
    write(out/'audit.json',dict(recipe=sha(recipe),replay=replay,proposals=audit))
    result=assemble(work/'plan.json',out/'assembly')
    print('Groups, components, unique images',len(result['groups']),
          result['incorporated'],result['unique_images'])
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for arg in ('recipe','work','out'):
        p.add_argument(arg,type=Path)
    p.add_argument('--replay',action='store_true',help='Assemble from supplied verified edge reports')
    run(**vars(parse_paths(p,writes='work',exports='out')))


if __name__=='__main__':
    main()
