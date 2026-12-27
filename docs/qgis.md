# Optional QGIS review workflow

**Design proposal for a later release.** A local trial on Windows with QGIS 3.44.16 read the synthetic survey example, reopened the result after relocation and checked XYZ coordinates and a rendered preview. There is no installed QGIS export command yet. Keep reconstruction, offline viewers and map editions usable without QGIS.

## First milestone · Open in QGIS

### Local map review prototype

The [development adapter](../tools/local_review.py) was separately tested in
QGIS 3.44.16 on Windows with a real cave. It is a developer experiment for
metric plans with known bounds. It does not read arbitrary projects or solve
the registration. Keep field recipes, paths and GPS data private.

Run `python tools/local_review.py STAGE NEW_OUTPUT` from a QGIS Python
environment with NumPy and GDAL. Use a trusted local stage and an empty
destination path that does not yet exist. To audit a relocated project,
copy its QGZ, GeoPackage and all five TIFFs to a second folder and use
`python tools/local_review.py STAGE SECOND_FOLDER --verify`. The stage is
required for comparison only. Opening the project needs no original inputs.

The test stage contains a UTF-8 local.json and Raven.npy, Drone.npy and X5.npy.
The arrays are north-up point counts sharing the declared bounds. The colour
and grayscale rasters have the same extent and square pixels. Required JSON fields
are title, bounds (west, south, east, north), images (scene and plan paths),
sources (each sensor's in_plan point count), pins (name, note, xy and optional
lat/lon), cuts (name, id, XY line vertices, n and two sample spans), and routes
(name, start and end seconds and XYZ line vertices). Z is relative height.
The four themes separate cartography, projected point presence and estimated
camera paths. A cell can include both surface and underground measurements.

The prototype deliberately uses a local engineering CRS with no ellipsoid.
PROJ can emit conversion warnings. Never force it into a geographic CRS.
Before launcher integration, support optional sensors, enforce configured
storage roots, validate the staging schema and test on macOS and Linux.

### Planned survey export

Add an optional export after survey validation. Write to a new folder. Keep a portable GeoPackage as the data product, with a styled project using relative paths, a preview, instructions and an inventory. Use a separate adapter in the installed QGIS Python environment for project generation. Keep QGIS out of the core Python environment. Allow a portable data export when QGIS is absent. Start with one-way review. Keep original inputs, adjustments and accepted geometry immutable.

* Use the survey run's verified station CSV, original shots, recorded aliases and per-shot corrections. Preserve leading zeros, namespaces, original endpoints and canonical IDs. Retain missing values as nulls. Stop on changed hashes or unmatched IDs.
* Store stations as PointZ and adjusted legs as LineStringZ. Record shot IDs, observed and adjusted values, depth datum, weighting, bearing convention, closure and validation status. A loop residual belongs to a cycle, with the closing observation identified for traceability. Keep unresolved locations in a table without geometry.
* Give reviewers toggles for observations, corrections and limitations. Make a clear distinction between measured centrelines, inferred passages and mapped walls. Carry the original review status through export.
* Start with the synthetic loop. Test unknown scale, no loops, failed closures, alias collisions, edited inputs, missing dependencies, paths with spaces and non-ASCII characters. Reopen a copied folder in Windows, macOS and Linux. Compare layer counts, geometry, topology, units, labels, extent and data sources. Verify operation offline.

## Second milestone · Surface context

Local metres need an explicit engineering frame. Never assign an Earth CRS from the title coordinates, an arbitrary origin, or a north label. Keep unscaled photographic groups separate. For a geographic overlay require a reviewed registration including scale, orientation, horizontal CRS, vertical reference, control IDs and independent checks. Record the transformation and its uncertainty. Test on a surveyed entrance with independent surface controls.

Add optional entrance points, survey checks, section cuts, camera coverage, gaps, and residual vectors. Support registered orthophotos and terrain rasters. Preserve original coordinates and feature IDs for drill-down. Do not use surface GPS to imply underground accuracy.

## Third milestone · Review and publication

Keep QGIS annotations in a separate proposed-changes layer. Require explicit review before importing edits. Keep [map editions](map-editions.md) authoritative for styled print products. Build any public export from an approved allowlist into a fresh dataset. Inspect geometry, metadata, attachments, paths and auxiliary files. Hiding a layer does not redact it. Keep private projects local. Website delivery remains a separate approval and publishing step.

[QGIS project files and relative paths](https://docs.qgis.org/3.44/en/docs/user_manual/introduction/project_files.html)
