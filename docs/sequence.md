# Independent photo sequences

For multiple camera streams, see [component discovery and assembly](component-network.md).

CaveFlow 0.3 development feature, command line only. Use this for underwater
photographs where the cameras supply the geometry. Start a dry survey with
the measured LiDAR geometry. Keep the two solutions separate until the
waterline tie has independent support.

## Start a blind run

For a completed sequence, [audit unregistered photographs or rerun a short interval](sequence-audit.md).

Use Python 3.11+ with `python -m pip install ".[features]"` from the checkout.
Put COLMAP 4.2.1 on PATH or pass its executable with `--colmap`. Keep the
reference model, previous databases, derived renders and prior poses outside
the input directories. Never calibrate against the comparison model.

Give each physical camera and lens setting its own flat folder of original
JPEGs in natural filename order. Check the order across numbering resets.
Do not interleave unsynchronised cameras. Use new local run directories on
fast storage. Allow space for the database and temporary files above the
default 50 GiB free-space reserve. For example, without a storage profile:

```sh
python -m caveflow.sequence photos/A runs/A
python -m caveflow.sequence photos/B runs/B
python -m caveflow.sequence_graph runs/A reports/A-graph.json
python -m caveflow.sequence_graph runs/B reports/B-graph.json
python -m caveflow.sequence_review runs/A reports/A --title "Camera A"
python -m caveflow.sequence_review runs/B reports/B --title "Camera B"
python -m caveflow.sequence_links runs/A runs/B reports/ab.json --stride 5
python -m caveflow.sequence_check runs/A runs/B reports/ab.json reports/ab-check.json
```

Add `--gpu` to the first two commands for a supported GPU build. With a storage
profile, supply `--config` to each command and use absolute paths within the
configured roots, including the input links report. Keep the same A/B order.
Start a new run after failure and keep logs for diagnosis.

## What to review

- The sequence stage records input hashes and a pair list, extracts SIFT at
  a maximum edge of 1920 pixels, matches each image to the next ten, then
  maps with a shared RADIAL camera per folder. These are test settings.
  Change `--edge` and `--window` in separate trials. Recheck hashes before
  comparing trials. GPU results can vary.
- The graph report measures image connectivity at several inlier thresholds.
  Inspect poorly connected intervals before attempting dense processing.
  Image registration counts are not surface coverage.
- Open each component HTML file locally. Each has its own origin, orientation
  and scale. The viewer filters weak tracks and distant outliers for display.
  Consult the full sparse models and summary for quantitative work. Count an
  exposure in two components only once when reporting registration.
- Cross-camera search proposes image pairs using descriptors and two-view
  geometry. A larger stride samples fewer query images. Repeat promising
  searches with stride 1 and a fresh report name. Missing proposals do not
  establish missing photographic overlap.
- The check compares corresponding sparse points under a similarity fit.
  It partitions the query sequence into contiguous groups, withholding shared
  partner images and tracks from training. Residuals are fractions of the
  second camera's range to the point. A value of 0.01 means 1% of that range.
  Inspect the test counts and distribution across groups. Missing scores
  mean inadequate evidence. The 2.5% inlier diagnostic is not a survey grade.
  The underlying camera solutions still use all registered photographs.

No check merges geometry. Look for repeatable performance on separate rocks
over the full overlap before joint adjustment. Save a candidate and lock its
settings, scale rules and exclusion rules before revealing independent
reference data. Keep external validation results separate from tuning.

## Correct an overlapping pair on a separate working copy

Use the following development commands after reviewing the individual
components. Replace 0 and 1 with the component IDs in A and B. Replace
the two example filenames with an interval in A where drift is suspected.
Choose the interval before evaluating the correction. These examples use
direct paths without a storage profile. With a profile, keep the three
trial directories in working storage and the two reports in output storage.

```sh
python -m caveflow.sequence_bridge runs/A runs/B reports/ab.json reports/tracked.json --models 0 1
python -m caveflow.sequence_bundle runs/A runs/B reports/tracked.json runs/joint --models 0 1 --min-views 2 --refine --steps 100
python -m caveflow.sequence_bundle runs/A runs/B reports/tracked.json runs/repeat --models 0 1 --min-views 2 --refine --steps 100 --seed 41
python -m caveflow.sequence_bundle runs/A runs/B reports/tracked.json runs/span --models 0 1 --min-views 2 --refine --steps 100 --hold-span img0102.JPG img0121.JPG
python -m caveflow.sequence_decision runs/joint runs/repeat runs/span reports/decision
```

The bridge interpolates image ranks from existing proposals and checks nearby
tracked descriptors with reciprocal matching and a two-view geometry test.
Use it on an ordered overlap. Split at reversals or camera restarts. It does
not require synchronised clocks. The default search radius is four images.

The bundle solver groups tracks that share a rounded pixel and drops
ambiguous families. With the options above each tie needs evidence in at
least two distinct photographs from each camera. It estimates a single
similarity from training ties, then uses robust bundle adjustment. Each
training tie becomes one point with observations from both cameras.
The default lens settings are fixed. `--refine` adjusts each focal length
and radial distortion while keeping principal points fixed. `--anchor A`
or `--anchor B` locks one trajectory and its calibration. Optional
`--polish` runs a second robust solve. Keep settings identical across runs.

The first two runs withhold about a quarter of paired tracks, stratified
by order of first appearance. The interval test excludes cross-camera ties
touching the selected A images, while retaining ordinary within-camera
observations. The initial single-camera reconstructions have already seen
the photographs. This tests the correction and does not replace external
validation. Different splits can reuse some of the same test rocks.

Each withheld rock is triangulated separately on both sides. The report
compares 3D separation relative to B range and symmetric pixel transfer.
Additional single-camera controls predict a withheld observation per track.
The experimental checks require at least 5% improvement in both the median
and 90th percentile for both cross-camera measures. Caps are 2.5% and 5%
of range and 10 and 25 pixels respectively. Any invalid final projection,
more than 5% regression in a third's median or in a camera's control median
or 90th percentile, or lack of solver convergence blocks the candidate.
These are trial criteria for high-resolution imagery, separate from the
surface recovery stopping rule. They do not imply a survey grade.

Use the main run's `model` only if `decision.json` says `passed-local-checks`.
The model excludes held-out observations from its sparse points. Image
names use A/ and B/ prefixes to avoid collisions. Resolve these prefixes
to the original folders for subsequent processing. Camera, image and point
IDs are local to the new model. The preview filters weaker points.
Retain the original independent components and reports. Do not splice
unadjusted neighbouring blocks into the new coordinate frame.
