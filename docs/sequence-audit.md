# Recheck an incomplete photo sequence

Install the [scientific tools](sequence.md) and use one ordered camera stream.
Keep the previous reconstruction and validation data separate. Use new paths
for every trial. These commands produce local candidates in arbitrary units.

## Find missing views

```sh
python -m caveflow.sequence_unplaced work/first out/audit
```

Use a completed single-camera sequence. Close writers first. The diagnostic
rejects nonempty SQLite transaction logs and reads the immutable database.
It compares the inventory, image IDs, matched coordinates and model hashes.
Never remove transaction files to force an audit.

In `audit.json`, each missing photo has an entry in `photos`. An empty
object indicates no verified database pairs to registered images. A link
can lack a usable 3D track. The test collapses repeated observations of
one track family, rejects ambiguous associations and requires at least
24 families per candidate. Two disjoint track splits check the pose.

The test then excludes query pixels involved in the 3D correspondences
and checks spare matches against registered photos earlier and later in
the stream. Each scored pair needs 15 distinct matches, at least 90% in
front, median error at most 10 equivalent pixels and 90th percentile at
most 25. A failed scored pair, weak pose or missing side keeps the result
on hold. The pose and checks are evidence for review only. An unplaced
view can still be valuable in a separate short reconstruction.

## Retry with a wider interval

```sh
python -m caveflow.sequence photos work/local --span IMG0100.JPG IMG0135.JPG --window 35 --edge 3072 --features 12000 --min-model 4
python -m caveflow.sequence_review work/local out/local
```

Both filenames are included in natural order. The selected interval must
contain at least five original photos. The image list and checksums stay
with the run. Only the selected photos are supplied for feature extraction.
With a storage profile, the photos argument resolves under source. Keep
working and output paths local. Avoid copying full photo folders.

A short window can miss a returning view. The example tests all 630
pairs in 36 photos. The default window is 10, the maximum is 100. The
default feature budget is 6,000 per image. Large feature budgets and
full-resolution images increase memory and disk costs. Start small.
Change one setting per experiment where possible. Small components can
be fragile. Compare common poses at both ends and use observations left
out of the fit before accepting a connection. Try [another camera](sequence-gap.md)
if the same break persists. Keep local fragments separate if needed.

## Compare repeated fits

Use [visibility checks](visibility.md) first. Freeze a set of independent
feature IDs and error groups before fitting. Write a JSON object with
`target`, `baseline` and `trials`. Each baseline group is a dictionary of
feature IDs to nonnegative pixel errors. Each trial must have exactly the
same group and feature IDs. For a synthetic example run this Python snippet
in a fresh folder.

```python
import json
from pathlib import Path

def measures(offset):
    return {"wall": {str(i): offset+i/20 for i in range(15)},
            "floor": {str(i): 2+i/20 for i in range(15)}}

with Path("checks.json").open("x") as file:
    json.dump(dict(target="wall", baseline=measures(14),
                   trials={"split-a": measures(6), "split-b": measures(7)}), file)
```

Run `python -m caveflow.sequence_stability checks.json out/stability`.
Inspect `decision.json`. A review recommendation needs at least two fits,
ten observations per group, a 5% median improvement at the target and
no group with more than 5% deterioration in its median or 90th percentile.
Candidate medians must be at most 10 px and 90th percentiles at most 25 px.
A billion-pixel failure sentinel holds the test. Optional fields `minimum`,
`gain` and `regression` set the count and fractional tolerances. These
are pose diagnostics, separate from the recursive surface coverage rule.

The tool checks the supplied values. It cannot establish physical feature
identity, independence or completeness of the trial list. Include failed
fits. Keep decisions on hold when views lack coverage. No command here
moves an existing camera or merges source components.
