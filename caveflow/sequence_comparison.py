"""Blind trajectory comparisons. All orientations map camera axes into world axes."""
import numpy as np


def thirds(streams, order, identities, reserved=()):
    """Return two fit sets, two opposite test sets and an optional transition set.

    Use the outer floor(n / 3) photos of each stream. Allocate remainders to
    the middle. Input must already be deduplicated by original file digest.
    """
    n = len(streams)
    if n != len(order) or n != len(identities) or not n:
        raise ValueError("Expected one stream, order and identity per exposure")
    if len(set(identities)) != n:
        raise ValueError("Duplicate exposure in comparison")
    if len(set(zip(streams, order))) != n:
        raise ValueError("Ambiguous acquisition order")
    held = set(reserved)
    if not held.issubset(range(n)):
        raise ValueError("Unknown reserved index")
    early, late = [], []
    for stream in sorted(set(streams)):
        ids = sorted((i for i, s in enumerate(streams) if s == stream), key=order.__getitem__)
        m = len(ids) // 3
        if not m:
            raise ValueError("Insufficient photos for thirds")
        early.extend(ids[:m])
        late.extend(ids[-m:])
    return ([i for i in early if i not in held], [i for i in late if i not in held],
            sorted(held))


def geometry(x):
    """Return RMS spread and secondary/primary singular value ratio."""
    a = np.asarray(x, dtype=float)
    if a.ndim != 2 or a.shape[1] != 3 or len(a) < 3 or not np.isfinite(a).all():
        raise ValueError("Need at least three finite camera centres")
    centred = a - a.mean(0)
    sv = np.linalg.svd(centred, compute_uv=False)
    if sv[0] <= 0:
        raise ValueError("Coincident camera centres")
    return float(np.linalg.norm(centred) / np.sqrt(len(a))), float(sv[1] / sv[0])


def similarity(x, y):
    """Least squares fit for y = scale * R @ x + t, no trimming or reflection."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    if x.shape != y.shape:
        raise ValueError("Pair rows before fitting")
    condition = min(geometry(x)[1], geometry(y)[1])
    if condition < 1e-6:
        raise ValueError("Rotation about the baseline is underconstrained")
    a, b = x.mean(0), y.mean(0)
    u, singular, vt = np.linalg.svd((y-b).T @ (x-a))
    if np.linalg.det(u @ vt) < 0:
        u[:, -1] *= -1
        singular[-1] *= -1
    rotation = u @ vt
    scale = float(singular.sum() / np.sum((x-a)**2))
    if not np.isfinite(scale) or scale <= 0:
        raise ValueError("No positive scale")
    return scale, rotation, b - scale * rotation @ a, condition


def _rotations(r, n):
    a = np.asarray(r, float)
    if (a.shape != (n, 3, 3) or not np.isfinite(a).all()
            or not np.allclose(a.transpose(0, 2, 1) @ a, np.eye(3), atol=1e-6)
            or not np.allclose(np.linalg.det(a), 1, atol=1e-6)):
        raise ValueError("Expected proper camera-to-world rotations")
    return a


def compare(x, y, camera, reference, fit, test):
    """Predict held centres and orientations. Use the full reference diameter.

    Returns signed errors in reference axes, angular differences in degrees,
    and the fit. No modification of either model. Condition below 0.05 is
    a caution about the translational baseline, not an accuracy estimate.
    """
    x, y = np.asarray(x, float), np.asarray(y, float)
    n = len(x)
    if x.shape != (n, 3) or x.shape != y.shape or not (np.isfinite(x).all() and np.isfinite(y).all()):
        raise ValueError("Invalid paired coordinates")
    camera, reference = _rotations(camera, n), _rotations(reference, n)
    i, j = np.asarray(fit), np.asarray(test)
    if (any(a.ndim != 1 or a.dtype.kind not in 'iu' or len(set(a)) != len(a)
            or np.any((a < 0) | (a >= n)) for a in (i, j))
            or not len(j) or set(i) & set(j)):
        raise ValueError("Use distinct, disjoint fit and test rows")
    scale, r, t, condition = similarity(x[i], y[i])
    diameter = max(float(np.linalg.norm(y - pt, axis=1).max()) for pt in y)
    diff = scale * (x[j] @ r.T) + t - y[j]
    relative = (r @ camera[j]) @ reference[j].transpose(0, 2, 1)
    angle = np.degrees(np.arccos(np.clip((np.trace(relative,axis1=1,axis2=2)-1)/2, -1, 1)))
    return dict(scale=scale, rotation=r, translation=t, diameter=diameter,
                conditioning=condition, weak=condition < .05, residual=diff,
                percent=100 * np.linalg.norm(diff, axis=1) / diameter, degrees=angle)
