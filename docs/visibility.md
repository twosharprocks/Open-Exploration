# Foreground and visibility checks

Use this diagnostic before comparing two reconstructions in the same local
frame. It works offline from calibrated projections and an independent stereo
or measured range image. It does not infer depth from a single photograph.

## Prepare one file per view

Project the same ordered 3D reference samples with the calibrated lens and pose
of each view. Use that view's pixel resolution and crop. Set the coordinates of
samples behind the camera to NaN. Use Euclidean range from the optical centre
in a common unit throughout. Convert axial depth to range before comparison.
Use the nearest measured surface where multiple observations share a pixel.
Leave holes unfilled. Exclude bad stereo matches and moving objects upstream.

```python
import numpy as np
from caveflow.visibility import rasterize, screen, shared_rays

# xy is M by 2, at pixel centres starting at (0, 0). Shape is (height, width).
observed, _ = rasterize(shape, xy, measured_range)
np.savez("view.npz", uv=projected_xy, distance=reference_range, observed=observed)
first = screen(projected_xy, reference_range, observed)
# Repeat with the same row identities in a second view.
second = screen(other_xy, other_reference_range, other_observed)
both = shared_rays(first, second)
print(first.counts(), first.relative[both])
```

Run `python -m caveflow.visibility view.npz results` with a fresh destination.
With `--config PROFILE` relative inputs resolve in working and results in
output. Use `--help` for options. No existing directory is replaced.

* `foreground.png` marks possible nearer obstacles in white. Treat it as a
  veto for this reference layer. A bad correspondence can also trigger it.
* `usable.png` shows pixels eligible for depth testing. They include both
  signs of disagreement. Black on both masks usually means insufficient
  evidence. Only projected samples are assessed.
* `rays.npz` retains status, signed fractional range difference and local
  support in original row order. `report.json` records codes, counts and
  thresholds. Counts refer to projections and can exceed distinct pixels.

The defaults accept at least three valid pixels in a 3 × 3 neighbourhood,
reject spread above 8% of its median and compare that median to the reference.
Differences within 5% count as consistent. Measurements at least 15% closer
are potential foreground. Reference samples over 5% behind the nearest
projected surface in a pixel are hidden. Conflicting foreground and usable
classifications veto the pixel. These thresholds are configurable starting
points. Record them before testing. The foreground veto censors large negative
residuals, so report rejected counts and inspect their distribution too.

For stereo, `cycle_mask(start, returned, forward_ok, reverse_ok, max_error=...)`
takes two N × 2 pixel arrays and two boolean vectors. Start the reverse match
at the actual forward match, then compare in the original image at the same
resolution. Check triangulation angles separately. Count occupied patches,
retain withheld features and test adjacent rock before changing any poses.
A round trip alone cannot validate scale or rule out repeated texture.
