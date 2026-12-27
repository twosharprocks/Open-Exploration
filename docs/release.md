# Experimental alpha 0.3.0a1

OpenExploration is a local toolkit for turning observations into reviewable cave maps and 3D models. CaveFlow is its Python application. The source is available under the [MIT licence](../LICENSE). The [first run](../README.md#first-run) uses synthetic observations. No field data, cloud account or AI service is required.

## Try it in one session

Open **Explore demo cave** in the [desktop application](standalone.md). Save a project and try **HTML viewer** and **Design map**. See the [presentation guide](presentation.md) for print proofs, command-line reproduction and details to keep private.

1. Build the synthetic loop and relief with the [alpha checklist](alpha.md). Inspect a plan, elevation and 3D model. Find the intentional opening.
2. Start the [desktop](desktop.md). In Match points, practise placing a feature in several photographs. Inspect an alternative view and reject a bad match. Check what happens to the independent residuals.
3. With the tags extra installed, open [AprilTags](tags.md#check-registered-plates) from Photos. Identify the oversized plate. No printer or camera is required.
4. Try a small copy of your own survey using the [field workflow](field-to-release.md). Preserve source observations, independent controls, rejected matches and unresolved openings.

## Changes in this build

- Build [sparse underwater reconstructions](sequence.md) from original photographs. Select a short interval directly in a larger photo directory.
- Compare independently reconstructed camera streams, run local bundle adjustment and [check different routes through a network](component-network.md).
- [Audit missing photographs](sequence-audit.md), [try a second camera](sequence-gap.md) and check for [foreground obstruction](visibility.md). Preserve gaps when repeated fits fail independent checks.
- These experiments use the Python command line. Install the features extra and a separate COLMAP executable for full photographic work. The desktop demo still runs offline without them.
- Keep previous projects and run folders. Review completed outputs from earlier versions where compatible. Start a fresh processing run for this version.

## Compatibility and limits

The test matrix covers Python 3.11 and 3.12 on Windows and Linux, plus Python 3.12 with the camera extra on macOS. The desktop requires Tk. External COLMAP, GPU reconstruction, Blender, camera formats and device drivers need separate verification on your hardware. A successful synthetic check does not establish field accuracy. Do not infer a survey grade, safe route or connection from a rendering.

## Sharing and feedback

Use a new output folder. Keep originals, photo picks, manifests, camera names and diagnostic logs private. Remove GPS and location clues from examples. Obtain permission before sharing any field material. The code licence does not grant rights to a cave dataset, logo or third-party software.

Report the operating system, Python version, CaveFlow version, extras, smallest synthetic reproduction, expected result and actual result. Tell us where the workflow became unclear. See [contributing](../CONTRIBUTING.md).
