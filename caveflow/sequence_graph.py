"""Screen sequential image connections before interpreting a sparse reconstruction."""
import argparse
import json
from pathlib import Path
import sqlite3
from .__main__ import sha, write
from .storage import parse_paths


def screen(names, edges, minimum=15):
    """Count geometrically supported pairs crossing each cut in capture order."""
    if len(names) < 2 or len(set(names)) != len(names) or minimum < 1:
        raise ValueError('Expected distinct images and a positive inlier threshold')
    order = {n:i for i,n in enumerate(names)}
    neighbours = [set() for n in names]
    delta = [0] * len(names)
    count = 0
    for a,b,n in edges:
        if a not in order or b not in order or a == b or n < 0:
            raise ValueError('Invalid edge')
        i,j = sorted((order[a], order[b]))
        if n < minimum or j in neighbours[i]:
            continue
        neighbours[i].add(j)
        neighbours[j].add(i)
        delta[i] += 1
        delta[j] -= 1
        count += 1
    cuts = []
    running = 0
    for i,d in enumerate(delta[:-1]):
        running += d
        if running <= 1:
            cuts.append(dict(left=names[i], right=names[i+1], pairs=running))
    sizes = []
    visited = set()
    for i in range(len(names)):
        if i in visited:
            continue
        todo = [i]
        visited.add(i)
        size = 0
        while todo:
            size += 1
            for j in neighbours[todo.pop()]:
                if j not in visited:
                    todo.append(j)
                    visited.add(j)
        sizes.append(size)
    return dict(minimum=minimum, edges=count, groups=sorted(sizes,reverse=True),
                isolated=[names[i] for i,n in enumerate(neighbours) if not n], fragile_cuts=cuts)


def analyse(work):
    receipt = json.loads((work/'input.json').read_bytes())
    if sha(work/'pairs.txt') != receipt['pair_hash']:
        raise ValueError('Changed pair list')
    names = [r['name'] for r in receipt['images']]
    db = (work/'images.db').resolve()
    if json.loads((work/'matches_importer.json').read_bytes())['exit'] != 0:
        raise ValueError('Matching did not finish')
    # Mapping can keep a WAL open. Use one consistent read transaction.
    con = sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)
    try:
        con.execute('BEGIN')
        identities = dict(con.execute('select image_id,name from images'))
        if set(identities.values()) != set(names) or len(identities) != len(names):
            raise ValueError('Database and manifest disagree')
        edges = []
        for pair_id,n in con.execute('select pair_id,rows from two_view_geometries'):
            i,j = divmod(pair_id, 2**31-1)
            edges.append((identities[i],identities[j],n))
    finally:
        con.close()
    return dict(input_sha256=sha(work/'input.json'), checks=[screen(names,edges,m) for m in (15,50,100)])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('work',type=Path)
    p.add_argument('report',type=Path)
    a = parse_paths(p,writes='',exports='report')
    result = analyse(a.work)
    a.report.parent.mkdir(parents=True,exist_ok=True)
    write(a.report,result)
    for r in result['checks']:
        print(r['minimum'],r['edges'],r['groups'][:8],len(r['isolated']))


if __name__=='__main__':
    main()
