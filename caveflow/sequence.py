"""Image-only sparse reconstruction from one ordered underwater camera stream."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3

from PIL import Image

from .__main__ import sha, write
from .depth_bank import command
from .storage import parse_paths


def order(name):
    return tuple((0, int(s)) if s.isdigit() else (1, s.casefold())
                 for s in re.split(r'(\d+)', name))


def inventory(folder, span=None):
    """Accept a single flat stream of unique, upright photos in natural filename order."""
    files = sorted(folder.iterdir(), key=lambda p: (order(p.name), p.name))
    if span is not None:
        names = [p.name for p in files]
        if len(span) != 2 or any(n not in names for n in span):
            raise ValueError("Choose existing first and last filenames")
        first, last = map(names.index, span)
        if last < first:
            raise ValueError("Reversed photograph interval")
        files = files[first:last+1]
    records = []
    hashes = set()
    size = None
    camera = None
    for p in files:
        if (not p.is_file() or p.resolve().parent != folder.resolve() or p.is_symlink()
                or p.suffix.lower() not in ('.jpg', '.jpeg', '.png')
                or p.name.startswith('#') or any(x.isspace() for x in p.name)):
            raise ValueError(f'Select only photos with simple names in one folder: {p.name}')
        h = sha(p)
        if h in hashes:
            raise ValueError(f'Duplicate photograph: {p.name}')
        hashes.add(h)
        with Image.open(p) as im:
            exif = im.getexif()
            model = str(exif.get(272, '')).strip('\x00 ')
            if im.format not in ('JPEG', 'MPO', 'PNG') or im.tell() or exif.get(274, 1) != 1:
                raise ValueError(f'Check image format and orientation: {p.name}')
            if size and (size != im.size or model != camera):
                raise ValueError(f'Split cameras or image dimensions: {p.name}')
            size, camera = im.size, model
        records.append(dict(name=p.name, sha256=h))
    if len(records) < 5:
        raise ValueError('At least five exposures are needed')
    return dict(images=records, size=list(size), camera=camera)


def pairs(names, window):
    if window < 1 or window > 100:
        raise ValueError('Neighbour window must be 1 to 100')
    for i, name in enumerate(names):
        for other in names[i+1:i+1+window]:
            yield name, other


def start(images, work, exe, layout=None, window=10, edge=1920, reserve=50, gpu=False,
          span=None, features=6000, min_model=None):
    images, work = images.resolve(strict=True), work.resolve()
    exe = shutil.which(exe)
    if not exe or work.exists() or work.is_relative_to(images):
        raise ValueError('Provide COLMAP and a fresh run directory outside the images')
    if not (640 <= edge <= 8192 and 1 <= window <= 100 and 1 <= reserve <= 100000):
        raise ValueError('Invalid feature resolution, matching window or disk reserve')
    if not 1000 <= features <= 32000 or (min_model is not None and not 4 <= min_model <= 100):
        raise ValueError("Invalid feature budget or minimum model size")
    record = inventory(images, span)
    names = [item['name'] for item in record['images']]
    work.mkdir(parents=True)
    if layout:
        env = layout.scratch_env(work.relative_to(layout.working))
    else:
        tmp = work/'tmp'
        tmp.mkdir()
        env = dict(os.environ, TMP=str(tmp), TEMP=str(tmp), TMPDIR=str(tmp), SQLITE_TMPDIR=str(tmp))
    db = work/'images.db'
    listing = work/'pairs.txt'
    with listing.open('x', encoding='utf8') as f:
        for a,b in pairs(names, window):
            f.write(f'{a} {b}\n')
    write(work/'input.json', dict(**record, window=window, edge=edge, gpu=gpu,
          span=span, features=features, min_model=min_model,
          pair_hash=sha(listing), source=str(images), units='arbitrary'))
    selection = {}
    if span is not None:
        listing_images = work/'names.txt'
        listing_images.write_text(''.join(n+'\n' for n in names), encoding='utf8')
        selection['image_list_path'] = listing_images
    def run(name, **options):
        command(exe, work/(name+'.log'), reserve, name, env=env, database_path=db, **options)
    run('feature_extractor', image_path=images, **selection, **{
        'ImageReader.single_camera':1, 'ImageReader.camera_model':'RADIAL',
        'FeatureExtraction.num_threads':4, 'FeatureExtraction.use_gpu':int(gpu),
        'FeatureExtraction.max_image_size':edge, 'SiftExtraction.max_num_features':features})
    run('matches_importer', match_list_path=listing, match_type='pairs', **{
        'FeatureMatching.num_threads':6, 'FeatureMatching.use_gpu':int(gpu),
        'TwoViewGeometry.max_error':3.0})
    con = sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)
    try:
        rows = dict(con.execute('SELECT name,image_id FROM images'))
        if set(rows) != set(names) or con.execute('SELECT count(*) FROM cameras').fetchone()[0] != 1:
            raise ValueError('Photo set or calibration group changed during extraction')
        verified = con.execute('SELECT count(*) FROM two_view_geometries WHERE rows>=15').fetchone()[0]
    finally:
        con.close()
    write(work/'matching.json',dict(images=len(rows), pairs_15_or_more=verified))
    models = work/'models'
    models.mkdir()
    options = {} if min_model is None else {'Mapper.min_model_size': min_model}
    run('mapper', image_path=images, output_path=models, **options, **{
        'Mapper.num_threads':8,'Mapper.random_seed':23,
        'Mapper.ba_global_frames_ratio':1.25,'Mapper.ba_global_points_ratio':1.25,
        'Mapper.ba_global_max_refinements':2,'Mapper.ba_global_max_num_iterations':40})
    if inventory(images, span) != record:
        raise ValueError('Input photos changed during processing')
    return models


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('images',type=Path)
    p.add_argument('work',type=Path)
    p.add_argument('--colmap',default='colmap')
    p.add_argument('--window',type=int,default=10)
    p.add_argument('--edge',type=int,default=1920)
    p.add_argument('--span', nargs=2, metavar=('FIRST','LAST'), help='Inclusive filename interval')
    p.add_argument('--features', type=int, default=6000, help='SIFT features per photograph')
    p.add_argument('--min-model', type=int, help='Minimum images per local component')
    p.add_argument('--reserve',type=int,default=50)
    p.add_argument('--gpu',action='store_true')
    args,layout=parse_paths(p,writes='work',raw='images',with_layout=True)
    models=start(args.images,args.work,args.colmap,layout,args.window,args.edge,args.reserve,args.gpu,
                 args.span,args.features,args.min_model)
    print(models)


if __name__=='__main__':
    main()
