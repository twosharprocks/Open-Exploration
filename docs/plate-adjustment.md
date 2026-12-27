# Optional survey plates in guided processing

**Leave survey plates Off for ordinary photos.** This is the default for new projects and for older runs without a plate setting. A registry, a folder name or a visible square cannot enable detection. Reconstruction still uses ordinary photographic features. Plate-free processing requires no tag software, measurements or field log.

## Choose a mode

In **Processing → Reconstruction**, choose an underwater photo stage. Open the button beside **Survey plates / AprilTags**, choose a mode, then select **Use settings → Preview stages**. Check the list before you run it. With no photo stage selected, the control stays disabled.

| Setting | What runs after sparse registration | What reaches stereo |
| --- | --- | --- |
| **Off** | No plate stage | Original registration |
| **Detect only** | Look for OE-001 through OE-010 in registered photos. Save IDs, views and exclusions. No CSV needed. | Original registration, even if plates are found |
| **Adjust with checks** | Test a local camera correction against measured plates and reserved natural features | A passing copy after review, otherwise the original registration |

A saved run remembers its mode on resume. To change it, preview the new settings and choose **New run**. Earlier results stay separate. The manual [plate inspection tools](tags.md) still run on explicit request. Raven tracking and existing survey controls stay separate.

## Try it from a terminal

Use the [guided photo setup](reconstruction.md) to prepare a saved project. These examples are alternatives. The first starts ordinary CPU registration. The others create separate runs. Omit mode flags to resume. From source, detection uses the `tags` extra. Adjustment uses OpenCV and SciPy, both available in the `features` extra.

```sh
python -m caveflow process Photos --photos sparse --plates off --run
python -m caveflow process Photos --new --photos sparse --plates detect --run
python -m caveflow process Photos --new --photos sparse --plates adjust --plate-registry registry.csv --plate-log deployment.csv --deployment trip01 --withhold OE-003,OE-006 --run
```

## When a measured adjustment is worth trying

1. Use one deployment, one underwater photo folder, one lens and one connected, unscaled registration. Prepare perspective images before processing 360 footage.
2. Follow the [field log and calibration guide](tags.md). Measure the outside black edges on both axes after mounting. The 100 mm acrylic backing is never the scale observation. A plate that can move on its clip cannot serve as a fixed control without evidence of stability.
3. Before fitting, reserve at least two distinct measured IDs as checks. Leave at least two other measured plates at separate placements for fitting. Spread both groups across the area of interest. Each usable plate needs at least three good views. Keep independent longer measurements for field validation.
4. Review `decision.json` and the component observation files. Check the IDs, omissions, camera positions and changes in error. No detections, missing usable controls, disconnected geometry or a rejected fit leave the original registration in use. Missing or changed input files require attention. Choose a fresh Off run to proceed without the records.
5. For dense processing, **Run all** pauses before stereo. Inspect the separate candidate in 3D if one passed. Resume only if the result is credible. To keep the original fit after a passing trial, start a new run with plates Off.

## How to interpret the result

The baseline uses one median scale from the fitting plates alone. The local fit holds the first pose and lens intrinsics fixed and adjusts the other cameras, selected natural points and rigid measured rectangles. Tracks near detected tags are excluded. Separate natural tracks and the reserved plates check the correction. These checks are withheld from this adjustment only. All photographs may already have influenced the initial COLMAP registration.

The median worst-axis error on reserved plates must improve by at least 5% relative and 0.05 percentage points absolute. Each usable fit and check plate must finish within 2%. No check may worsen by more than 0.1 percentage points. Additional limits screen camera motion and leave-one-view-out projection errors on natural features. These experimental thresholds cannot establish a survey grade.

A passing `candidate/model` contains adjusted camera poses and the fitted subset of sparse points in the original local units. The separate `plate-scale.glb` and `plate-scale.html` views use metres relative to the first camera. Checked surface export also supplies a scaled view when the candidate is used. Neither north nor a geographic position follows from known plate dimensions. Validate scale and drift independently before relying on measurements.
