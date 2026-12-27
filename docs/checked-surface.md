# Reconstruct and inspect a surface

Use a checked camera group. This step removes unsupported triangles from a Poisson reconstruction. It keeps the original camera frame and saves new review products. A strong depth count alone cannot detect a shared error in the camera path.

## Start with photos

In the development desktop choose **Processing → Reconstruction → Checked surface 960**. See [guided reconstruction](reconstruction.md) for source types and calibration. Use 5–24 overlapping, single-lens perspective underwater photos per folder. Each folder remains separate. Registration runs on CPU. Inspect the sparse result before resuming. Both GPU modes need CUDA-enabled COLMAP 4.2 and an NVIDIA GPU. Install SciPy for filtering, for example with `python -m pip install ".[surfaces]"` from the source tree.

The new mode uses a maximum 960 px image edge, seven automatic sources, photometric stereo and Poisson reconstruction. Fusion requires three supporting pixels and uses thresholds of 1.5 px reprojection and 0.008 relative depth error. A separate checkpoint allows retrying the filter after a completed stereo run. Changed inputs invalidate the corresponding checkpoint. Use **New run** for a new selection.

## Reuse an existing stereo run

The filtering and export step runs on CPU. It accepts a single complete COLMAP stereo directory with `fused.ply` (coloured), `mesh.ply` (triangles), undistorted pinhole `sparse/images.bin` and `sparse/cameras.bin`, plus matching single-channel `stereo/depth_maps/<photo>.photometric.bin` files. Keep the original directory intact. Do not mix different scales, resolutions, crops or processing runs.

```sh
python -m caveflow.checked_surface stereo/960 review-01 --reserve-gib 50
```

With a [storage profile](storage.md), paths are relative to working and output roots respectively. Otherwise supply local paths, with a new output folder outside the stereo tree. The 24-view limit applies to guided registration. Larger existing stereo groups can be filtered directly. Current limits include 20 million cloud points, three million mesh vertices and two million faces. Allow additional memory for the nearest-neighbour index, projected faces and viewer export. Split oversized work into separate validated components.

## What to review

* **model.html** and **model.glb** contain the same retained triangles. Colour is an inverse-distance blend of the three nearest fused points at each vertex. This is vertex colour, without a photographic texture atlas.
* **support.html** and **support.glb** show matching depth-map counts at the triangle centre. Orange means two, blue three to five and green six or more. Adjacent frames can share errors. These are support counts, not confidence probabilities. Distinct colour classes have separate vertex indices to keep boundaries sharp.
* **review.json** records input and output SHA-256 hashes, triangle counts and the fraction of inferred mesh area retained. This fraction does not estimate the fraction of the cave mapped. **triangles.npz** contains zero-based raw face indices and their support counts in output order.
* Units are local and unscaled. External GLB applications may display metres by convention. Verify scale independently. Inspect the offline HTML for a full triangle view if the desktop switches to point display on large meshes.

## Acceptance rules

Use the global median raw mesh edge as a spacing estimate. Require the longest triangle edge below three spacings, area over 0.001 square spacings, centroid distance to the fused cloud below one spacing and vertex distances below 1.5 spacings. Project each surviving centre into all undistorted targets. Require camera-axis depth within 2% and a matching ray more than 2° and less than 90° from the first matching ray in sorted photo-key order. Keep edge-connected components with at least 50 faces and at least two faces supported by three or more views.

The first-ray test is conservative and can be sensitive to filename order. The thresholds can reject thin structures or sparse evidence. Small holes can still be spanned. Check original photos, visible openings and the fused points before adopting a result. No points are added, no camera is moved and no automatic join is made.
