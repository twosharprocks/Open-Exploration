# Check the overlap between photographs

Use this check to find photos with little support from other angles. It reads existing COLMAP observations. There is no need for targets, original image files, an external reference, a GPU or a second registration. Keep the photo names and camera coordinates in the report private.

## Inspect a project

1. Open **3D preview → Trajectories**. Choose **Folder** for the first model and clear any comparison. Select a single binary component with `cameras.bin` and `images.bin`. For guided projects look inside the working sparse folder under `models`.
2. Select **Check features**, then **Flagged only**. Select a row or click the graph. The graph shows the number of stable features per photograph in filename order. A trough may mean low texture, little camera translation or a genuine lack of overlap.
3. Read the suggested partner photos below the table. Inspect the original views for the same stationary rock. Prefer features distributed around the image and at several depths. Check for moving divers, bubbles and lighting effects. Try the existing point matcher on an independent detail before changing a join.
4. **Save report** creates a new JSON file. Guided registration also writes a `*-natural.json` per component alongside `registration.json`. An unavailable check is recorded explicitly.

## Interpreting the numbers

A track links image measurements of one proposed feature. CaveFlow excludes the whole track if one photo contributes multiple observations. It uses tracks in at least four photos. It omits each observation in turn and intersects the remaining rays using the registered poses and lens model. The mean squared sine relative to the best common axis must reach the equivalent of 1.5° of spread. Weak intersections, points behind the camera and invalid predictions do not count as successful tests.

**Tested** counts usable predictions. **Median px** and **P90 px** measure distance from predicted to observed pixels at input resolution. A **stable** track requires every prediction within 3 pixels. Partner ranking prioritises the number of occupied cells of a 3 × 3 grid in the selected photo, followed by shared stable tracks. These are possible matches, not confirmed identities.

Review photos with fewer than 20 tests, a median above 3 px or a 90th percentile above 6 px on at least 20 tests, invalid predictions, fewer than four occupied cells, or no partner with eight stable tracks across three cells. These are screening thresholds. Image resolution, blur and track length influence the results. Use smaller components above 1.5 million eligible observations.

## Optional camera experiment

```sh
python -m caveflow.natural_review model overlap.json
python -m caveflow.natural_review model alternatives.json --test-poses
```

The second command needs SciPy. It tests one camera at a time with the other poses and intrinsics fixed. With at least 60 valid predictions, it splits features across image cells and fits each half separately. Each half needs 25 features across four cells. Each fit must improve the other half's median by at least 5% and 0.1 px without increasing the 90th percentile. Their predicted positions must agree to within 1 px at the 90th percentile.

Finally, both fits must improve the median without worsening the 90th percentile on at least 20 separate three-view tracks in four cells. These use just two other rays for depth and can sample a different surface. Insufficient evidence leaves the original solution in place. Even a passing result suggests inspection only. Never combine these individual experiments as a joint adjustment.

The original registration may have used all of these observations. These internal checks cannot detect every consistent drift or provide independent scale, north or a survey grade. Retain external controls and keep disconnected components separate.
