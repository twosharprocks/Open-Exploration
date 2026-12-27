"""Conservative visibility checks for calibrated projections, in ray-range units.

The caller supplies projections from its own lens model. Pixel centres start
at (0,0). Masks are diagnostic and never change a pose or a surface.
"""
import argparse
from dataclasses import dataclass
from inspect import signature
import json
from pathlib import Path

import numpy as np
from PIL import Image

from .storage import parse_paths


NAMES = ("outside", "hidden", "unknown", "boundary", "foreground",
         "near_disagreement", "far_disagreement", "consistent")
OUTSIDE, HIDDEN, UNKNOWN, BOUNDARY, FOREGROUND, NEAR, FAR, CONSISTENT = range(8)


def rasterize(shape, uv, distance):
    """Nearest sampled surface per pixel. Omit invalid and off-image rays."""
    if len(shape) != 2 or any(not isinstance(v, (int, np.integer)) or v <= 0 for v in shape):
        raise ValueError("Expected positive height and width")
    h, w = shape
    p, d = np.asarray(uv, float), np.asarray(distance, float)
    if p.ndim != 2 or p.shape[1] != 2 or d.shape != (len(p),):
        raise ValueError("Expected Nx2 pixels and N ranges")
    valid = (np.isfinite(p).all(axis=1) & np.isfinite(d) & (d > 0)
             & (p >= -.5).all(axis=1) & (p < [w-.5, h-.5]).all(axis=1))
    flat = np.full(len(p), -1, dtype=np.int64)
    x, y = np.floor(p[valid]+.5).astype(np.int64).T
    flat[valid] = y*w+x
    image = np.full((h, w), np.inf)
    np.minimum.at(image.ravel(), flat[valid], d[valid])
    image[~np.isfinite(image)] = np.nan
    return image, flat


@dataclass(frozen=True)
class Visibility:
    status: np.ndarray
    relative: np.ndarray
    support: np.ndarray
    foreground: np.ndarray
    usable: np.ndarray

    def counts(self):
        return dict(zip(NAMES, np.bincount(self.status, minlength=len(NAMES)).tolist()))


def screen(uv, distance, observed, *, radius=1, min_support=3,
           tolerance=.05, foreground_gap=.15, edge_spread=.08):
    """Compare projected ranges with a separate observed HxW range map.

    Only compare rays with a local consensus. Preserve both signs of mismatch.
    The returned usable image includes disagreements for subsequent testing.
    """
    if (not isinstance(radius, int) or not 0 <= radius <= 5 or
            not isinstance(min_support, int) or not 1 <= min_support <= (2*radius+1)**2
            or not 0 < tolerance < foreground_gap < 1 or not 0 < edge_spread < 1):
        raise ValueError("Check neighbourhood, support and relative thresholds")
    obs = np.asarray(observed, float)
    d = np.asarray(distance, float)
    ref, pix = rasterize(obs.shape, uv, d)
    h, w = obs.shape
    status = np.full(len(d), OUTSIDE, np.uint8)
    residual = np.full(len(d), np.nan)
    support = np.zeros(len(d), np.uint8)
    good = np.flatnonzero(pix >= 0)
    status[good] = HIDDEN
    # A nearer projected sample takes priority on a shared ray.
    good = good[d[good] <= ref.ravel()[pix[good]]*(1+tolerance)]
    status[good] = UNKNOWN
    padded = np.pad(np.where(np.isfinite(obs) & (obs > 0), obs, np.nan),
                    radius, constant_values=np.nan)
    offsets = np.arange(2*radius+1)
    for start in range(0, len(good), 16384):
        ids = good[start:start+16384]
        y, x = np.divmod(pix[ids], w)
        values = padded[y[:, None, None]+offsets[:, None],
                        x[:, None, None]+offsets].reshape(len(ids), -1)
        support[ids] = np.isfinite(values).sum(axis=1)
        enough = support[ids] >= min_support
        ids, values = ids[enough], values[enough]
        if not len(ids):
            continue
        mid = np.nanmedian(values, axis=1)
        edge = np.nanmax(values, axis=1)-np.nanmin(values, axis=1) > mid*edge_spread
        status[ids[edge]] = BOUNDARY
        ids = ids[~edge]
        delta = (mid[~edge]-d[ids])/d[ids]
        residual[ids] = delta
        status[ids] = np.select(
            (delta <= -foreground_gap, delta < -tolerance, delta > tolerance),
            (FOREGROUND, NEAR, FAR), default=CONSISTENT)
    def image(mask):
        result = np.zeros((h, w), bool)
        result.ravel()[pix[mask]] = True
        return result
    fg = image(status == FOREGROUND)
    # A pixel with conflicting classifications cannot be used in a pair.
    ids = np.flatnonzero(status >= NEAR)
    status[ids[fg.ravel()[pix[ids]]]] = BOUNDARY
    usable = image(status >= NEAR)
    return Visibility(status, residual, support, fg, usable)


def shared_rays(*checks):
    """Indices eligible for depth comparison in every view, even if inconsistent."""
    if not checks or any(c.status.shape != checks[0].status.shape for c in checks):
        raise ValueError("Need corresponding reference samples in every view")
    keep = np.ones(len(checks[0].status), bool)
    for c in checks:
        keep &= c.status >= NEAR
    return keep


def cycle_mask(start, returned, forward_ok, reverse_ok, *, max_error):
    """Gate pixel round trips. Start the reverse search at the actual match."""
    a, b = np.asarray(start, float), np.asarray(returned, float)
    f, r = np.asarray(forward_ok), np.asarray(reverse_ok)
    if (a.ndim != 2 or a.shape[1] != 2 or a.shape != b.shape or
            f.shape != (len(a),) or r.shape != f.shape or
            f.dtype != bool or r.dtype != bool or
            not np.isfinite(max_error) or max_error <= 0):
        raise ValueError("Expected paired Nx2 pixels, boolean flags and positive pixel tolerance")
    error = np.linalg.norm(b-a, axis=1)
    return f & r & np.isfinite(error) & (error <= max_error)


def run(source, out, **options):
    settings = signature(screen).bind(None, None, None, **options)
    settings.apply_defaults()
    options = settings.kwargs
    with np.load(source, allow_pickle=False) as data:
        check = screen(data["uv"], data["distance"], data["observed"], **options)
    out.mkdir(parents=True, exist_ok=False)
    np.savez_compressed(out/"rays.npz", status=check.status, relative=check.relative,
                        support=check.support)
    for name in ("foreground", "usable"):
        Image.fromarray(getattr(check, name).astype(np.uint8)*255).save(out/(name+".png"))
    report = dict(counts=check.counts(), options=options,
                  codes=dict(enumerate(NAMES)), relative="(observed-reference)/reference")
    (out/"report.json").write_text(json.dumps(report, indent=2)+"\n", encoding="utf8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--radius", type=int, default=1)
    parser.add_argument("--min-support", type=int, default=3)
    parser.add_argument("--tolerance", type=float, default=.05)
    parser.add_argument("--foreground-gap", type=float, default=.15)
    parser.add_argument("--edge-spread", type=float, default=.08)
    print(run(**vars(parse_paths(parser, writes="", exports="out")))["counts"])
