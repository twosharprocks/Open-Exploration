# Recover missing photographs against another camera

Experimental developer CLI for completed, single-camera COLMAP sequence runs.
It proposes a new local candidate without fitting the existing assemblies or
consulting a reference survey. Use a fixed photographic component with enough
overlapping rocks, plus an independently calibrated component from the query
camera. Keep validation models outside this workflow.

## Example

```sh
python -m caveflow.sequence_gap work/query work/reference work/calibration out/recovery --model 0 --component 1
```

Paths are the query sequence, reference sequence, calibration sequence and
a fresh output. Use the sequence roots containing input.json, images.db and
models. Use completed databases with SIFT descriptors and matching feature
order. Supply the normal --config storage profile where required.
The reference model ID defaults to 0. The calibration component ID is required.
Choose a component from the same camera, lens, housing, zoom, focus and image
processing settings as the query. Camera model strings and dimensions alone
cannot verify these conditions. The lens component may come from the query
sequence if its images are disjoint from the selected span.

Select a short window with --span FIRST.JPG LAST.JPG in inventory order,
inclusive. Include at least one registered photograph on each side. All images
in the window are localized independently. Registration in any numbered
query model counts as prior placement. A file absent from the inventory cannot
be detected. One incomplete edge blocks its whole gap. A photo outside the
window cannot provide a flank. This workflow needs distinct exposures, valid
feature databases and a component with a single calibration. It does not
synchronise camera clocks.

## Decisions and checks

1. Read verified reference observations from tracks with at least three views
   and at most 3 px mean track error. Match SIFT descriptors against each query
   separately. Keep distinct rounded query positions and reference rock families.
   Require a ratio at most 0.71 for a single vote. Repeated votes from distinct
   views can qualify below 0.88.
2. Solve a fixed-intrinsics pose using 2D query pixels and reference 3D points.
   Compare three seeded robust fits and refine with Cauchy loss. Require at least
   24 inliers within 12 original pixels across four cells of a 4 by 4 grid.
3. Divide reference families deterministically between two independent fits.
   Each half must support at least ten inliers across three cells. Cross-predict
   the other half's consensus at median ≤10 px and 90th percentile ≤25 px.
   Reject disagreements over 1 degree or 2.5% of median point range.
4. For each consecutive pair, exclude both endpoints of every existing verified
   query pair match from its respective pose fit, including
   repeated orientations sharing a rounded pixel. Refit against the reference,
   requiring at least 20 inliers per side. Check at least 15 distinct pair
   matches against both the withheld and final poses. Require at least 90%
   positive ray depths, median ≤10 and 90th percentile ≤25 equivalent
   focal-plane pixels using the larger of the two epipolar distances.
   These are internal screens, not metre accuracy or independent check shots.
5. Export all accepted gaps plus their bounding photos into a copy of the
   fixed reference. Only the added photographic observations extend existing
   tracks. Reopen the binaries and verify the original centres, orientations,
   calibration, point coordinates and observations. Read report.json before
   using the output. A partial run without that report is unfinalized.

## Reading the output

* matches contains indexed candidate evidence. fit/poses.json includes rejected
  poses for diagnosis. A returned matrix alone does not establish acceptance.
* checks/flanks.json records the two-sided decisions. fit/poses.json also
  records supplementary pair diagnostics on unused pixels, including longer
  baselines. Review contradictions beyond the immediately checked interval
  before any larger network adjustment.
* report.json lists recovery candidates and holds per missing run.
  candidate/model is a sparse COLMAP copy and candidate/preview.html displays
  the fixed points. No new surface, physical scale or merged global trajectory
  is implied. The original photographs are separate and retain their names.
* Preserve the logs and working manifests. Treat photographs, location data
  and all review pages as private pending release review.

For experiments the stages are available separately as sequence_candidates,
sequence_recover and sequence_flanks. Pass --robust to sequence_recover
to reproduce the automatic solver. Absolute pixel thresholds and gate counts
were trialled on high-resolution underwater imagery. Validate them on the
intended camera system before relying on the decisions.

## Check whether a local recovery fits a fixed assembly

Run this separate diagnostic from the development checkout. Pick at least
five validated photographs per side, in the order used in poses.json.
Use the assembly prefix for the query camera, including any trailing slash.

```text
python -m caveflow.sequence_transfer QUERY REFERENCE RECOVERY/fit ASSEMBLY/model NEW_REPORT --left FIRST_LEFT LAST_LEFT --right FIRST_RIGHT LAST_RIGHT --prefix cam1/ --config PROFILE
```

The command reads the existing feature databases, local poses and fixed model.
It fits one similarity on each side and a third on both. Every fourth sorted
track family is reserved in training windows. Checks on either side exclude
all training families. These checks test the transfer of existing inliers.
The reference geometry and initial poses may already depend on them.

Inspect transfer.json for each direction and the joint fit. Each side needs
30 distinct unused families, at least 10 observations per image, median
error at most 10 px and 90th percentile at most 25 px both per image and
overall. A hold leaves the local candidate separate. A successful test only
recommends review. Always check the intervening pairs as well. The centre
differences in sensitivity are expressed in model units and as fractions
of median visible point distance. They measure disagreement between two
placements, not ground truth. The command never merges models.

## Diagnose a weak reference view

The experimental Python module `caveflow.sequence_parallax` checks whether
neighbouring photos predict the same feature in a target. Use calibrated
views with a shared lens and camera-from-world matrices. For each target,
form two sets of reciprocal feature pairs, earlier views and later views.
Keep the target out of both sets of supporting rays.

```python
from caveflow.sequence_parallax import triangulate, ranges
import numpy as np

# links[view] contains (target_pixel_index, support_pixel_index) pairs.
# pixels[view] contains Nx2 image coordinates in calibration pixels.
points = triangulate(target, poses, pixels, links, camera)
if points:
    xyz = np.stack([p[1] for p in points])
    uv = np.stack([p[2] for p in points])
    print(ranges(poses[target], xyz, uv, camera, range_cut))
```

The default requires at least two supporting views, a 3–80 degree ray
pair and agreement within a 7 pixel angular tolerance. Each result holds
the support count and angle, 3D point, target pixel, supporting views and
target index. Choose a positive range cut in reconstruction units before
comparing fits. Use new detections away from training features where possible.
Check counts, visibility and field coverage before interpreting residuals.
An empty bin supplies no evidence. Values at 1e9 are failure sentinels
for invalid projections, not measured errors. The target pose can influence
other poses in an existing bundle. Seek a separate camera before attributing
an error to a particular view. This diagnostic never updates a reconstruction.

Before comparing reconstructed surfaces, check for [foreground and occlusion](visibility.md)
on the same projected samples in both views.
