"""Audit unregistered photos against existing tracks in the same completed sequence."""
import argparse
from collections import defaultdict
from contextlib import closing
from pathlib import Path
import sqlite3

import numpy as np

from .__main__ import write
from .sequence_bundle import families
from .sequence_candidates import inventory, stamp
from .sequence_flanks import check, independent_pairs
from .sequence_network import fingerprints
from .sequence_recover import solve
from .storage import parse_paths


def distinct(rows, xy, groups):
    """One vote per pixel and physical track family. Reject ambiguous links."""
    by_pixel, by_family = defaultdict(set), defaultdict(set)
    best = {}
    for i, pid in rows:
        key = tuple(np.rint(xy[i]))
        family = groups[pid]
        by_pixel[key].add(family)
        by_family[family].add(key)
        pair = (int(i), int(pid))
        best[key] = min(best.get(key, pair), pair)
    return [(i, pid, groups[pid]) for key, (i, pid) in sorted(best.items())
            if len(by_pixel[key]) == len(by_family[groups[pid]]) == 1]


def _points(db, iid):
    r = db.execute("SELECT rows,cols,data FROM keypoints WHERE image_id=?", (iid,)).fetchone()
    if not r or r[1] < 2 or not r[0]:
        raise ValueError("Missing image features")
    uv = np.frombuffer(r[2], "<f4").reshape(r[0], r[1])[:, :2].astype(float)
    if not np.isfinite(uv).all():
        raise ValueError("Non-finite keypoint")
    return uv


def _links(db, missing, placed):
    import pycolmap as pc
    graph = defaultdict(list)
    for pair, count, cols, blob in db.execute(
            "SELECT pair_id,rows,cols,data FROM two_view_geometries WHERE rows>0 ORDER BY pair_id"):
        i, j = pc.pair_id_to_image_pair(pair)
        if (i in missing and j in placed) or (j in missing and i in placed):
            if cols != 2:
                raise ValueError("Unexpected match columns")
            a = np.frombuffer(blob, "<u4").reshape(count, 2)
            if i in missing:
                graph[i].append((j, a))
            else:
                graph[j].append((i, a[:, ::-1]))
    return graph


def _test(db, rec, index, target, links, uv, groups):
    hits = []
    evidence = []
    for other, pairs in links:
        im = rec.images[other]
        pixels = _points(db, other)
        if (im.num_points2D() != len(pixels) or pairs[:, 0].max() >= len(uv)
                or pairs[:, 1].max() >= len(pixels)):
            raise ValueError("Image feature indices differ from the model")
        for i, j in pairs:
            p = im.points2D[int(j)]
            if not np.allclose(p.xy, pixels[j], rtol=0, atol=.001):
                raise ValueError("Feature coordinates changed")
            if p.has_point3D():
                hits.append((i, int(p.point3D_id)))
        evidence.append((other, pixels, pairs))
    ties = distinct(hits, uv, groups)
    row = dict(links=len(links), families=len(ties), checks=[], status="hold")
    if len(ties) < 24:
        return dict(row, reasons=["Too few track families"])
    cam = next(iter(rec.cameras.values()))
    xyz = np.array([rec.points3D[p].xyz for _, p, _ in ties])
    u = uv[[i for i, _, _ in ties]]
    result, ok = solve(cam, xyz, u, [g for _, _, g in ties], robust=True)
    row.update(pose=result, reasons=list(result["reasons"]),
               tracks=[[i, p, int(g), bool(f)] for (i, p, g), f in zip(ties, ok)])
    if row["reasons"]:
        return row
    # Exclude every query pixel that contributed any 3D candidate.
    used = {tuple(np.rint(uv[i])) for i, _ in hits}
    sides = set()
    for other, pixels, pairs in evidence:
        im = rec.images[other]
        keep = [tuple(np.rint(uv[i])) not in used for i in pairs[:, 0]]
        ij = independent_pairs(uv, pixels, pairs[keep])
        if len(ij) < 15:
            continue
        a = np.asarray(result["matrix"])
        decision = check(a, im.cam_from_world().matrix(), uv[ij[:, 0]], pixels[ij[:, 1]], cam)
        row["checks"].append(dict(image=im.name, **decision))
        if decision["ok"]:
            sides.add(index[im.name] < index[target])
        else:
            row["reasons"].append("Failed withheld pair")
    if len(sides) != 2:
        row["reasons"].append("Missing two-sided checks")
    if not row["reasons"]:
        row["status"] = "review"
    return row


def audit(source, out):
    """Read a closed single-stream database and report candidates without merging."""
    import pycolmap as pc
    source, out = source.resolve(), out.resolve()
    if out.exists() or out.is_relative_to(source):
        raise ValueError("Choose a fresh output outside the sequence")
    def inputs():
        for suffix in ("-wal", "-journal"):
            side = source/("images.db"+suffix)
            if side.exists() and side.stat().st_size:
                raise ValueError("Use a completed database without pending transactions")
        models = {p.name: fingerprints(p) for p in sorted((source/"models").iterdir())
                  if p.is_dir() and p.name.isdecimal()}
        if not models or not all(models.values()):
            raise ValueError("No complete binary models")
        return dict(inputs=stamp(source), models=models)
    version = inputs()
    order = {name: i for i, name in enumerate(inventory(source))}
    placed = set()
    db_path = (source/"images.db").resolve(strict=True)
    with closing(sqlite3.connect(db_path.as_uri()+"?mode=ro&immutable=1", uri=True)) as db:
        names = dict(db.execute("SELECT image_id,name FROM images ORDER BY image_id"))
        if len(names) != len(order) or set(names.values()) != set(order):
            raise ValueError("Database and inventory differ")
        for model in version["models"]:
            rec = pc.Reconstruction(source/"models"/model)
            if len(rec.cameras) != 1 or not rec.is_valid():
                raise ValueError("Expected a valid single camera model")
            for i, im in rec.images.items():
                if not im.has_pose or names.get(i) != im.name:
                    raise ValueError("Database and model identities differ")
                placed.add(i)
        missing = names.keys()-placed
        graph = _links(db, missing, placed)
        photos = {names[i]: {} for i in sorted(missing)}
        for model in version["models"]:
            rec = pc.Reconstruction(source/"models"/model)
            groups = families(rec)
            for i, edges in graph.items():
                selected = [(j, a) for j, a in edges if j in rec.images]
                if selected:
                    photos[names[i]][model] = _test(db, rec, order, names[i], selected, _points(db, i), groups)
    if inputs() != version:
        raise ValueError("Sequence changed during audit")
    review = [name for name, rows in photos.items()
              if any(row["status"] == "review" for row in rows.values())]
    data = dict(version, total=len(names), missing=len(missing), linked=len(graph),
                review=review, photos=photos)
    out.mkdir(parents=True)
    write(out/"audit.json", data)
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    result = audit(**vars(parse_paths(parser, writes="", exports="out")))
    print(result["missing"], "missing,", result["linked"], "linked,", len(result["review"]), "for review")
