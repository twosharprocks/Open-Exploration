# Review camera trajectories

Open **3D preview → Trajectories** in the source desktop application. Select a COLMAP sparse model folder containing `images.bin` or a pose CSV. Choose **Check poses**. Add a second solution to compare the same exposures in different coordinate frames. Use **Flagged only** to focus on suspect photos, or click a position in the graph to select its row. **Save report** writes a new local JSON file. It includes photo names, so check privacy before sharing.

Choose [Check features](natural-features.md) with a single registered folder to test photographic overlap. Both reviews leave the models untouched. A flag describes an inconsistency, and either solution may explain it.

## Input

Use the same camera axes in both solutions, with X right, Y down and Z forward. Supply camera centres in a consistent Cartesian system per model. Rotations are proper camera-to-world matrices in row-major order. The reader converts COLMAP poses automatically. For CSV, put the photos in capture order within each stream. Each row needs a unique relative photo key. Example header and row

```csv
photo,stream,x,y,z,r00,r01,r02,r10,r11,r12,r20,r21,r22
cam1/001.jpg,cam1,0,0,0,1,0,0,0,1,0,0,0,1
```

The reader also accepts `photo_under_input` and `east,north,up`. It uses the parent path as the default stream. COLMAP uses numeric filename order within each directory. For mixed cameras, counter resets or renamed files, prepare an ordered CSV with explicit streams. Check original file digests separately. Exact photo keys alone cannot detect a renamed duplicate or a reused filename.

## Interpretation

* A single solution shows turn angles and step lengths relative to each stream’s median. Steps outside one third to three times typical length, stationary pairs, isolated photos and turns above both 45° and four times the median deserve a look. Uneven intervals or intentional turns can trigger these checks.
* In paired mode, the first solution determines order and streams. Only exact shared photo keys enter the test. Read both unmatched counts. The step ratio is the distance travelled in the first solution divided by the distance in the second, normalised by the stream median. A five-step median below 0.75 or above 1.25 flags a run. Orientation checks use the consensus rotation between solutions, flagging differences over 5°.
* Forward fits one similarity to the first third of each stream together and predicts the last third. Reverse swaps them. Position errors use the full diameter of the matched comparison centres as denominator. Middle photos have no held position result. A held error over 5% flags the photo when the fit is well conditioned. Scale change is 100 × (forward scale / reverse scale − 1). A magnitude over 2% raises a group warning even if there are no photo flags.
* At least three poses are required. End tests need at least three photos per stream and three non-collinear centres per fit. A second-to-first singular value ratio below 0.05 marks a weak baseline. Camera diameter evaluation is quadratic, so use coherent sections for very long tracks.
* These thresholds are inspection prompts. Check static overlapping rocks from other passes, independent measurements and loop closure before changing geometry. A reference from the same photos cannot establish absolute survey accuracy.

## Command line

From a source environment with NumPy installed, run

```sh
python -m caveflow.trajectory_review sparse/0 report.json --second other.csv
python -m caveflow.trajectory_review poses.csv check.json
```

Choose new report filenames. Existing files are protected. To repeat the synthetic checks, run `python -m unittest discover -s tests -p test_trajectory_review.py`.
