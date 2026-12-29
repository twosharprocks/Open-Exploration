# OpenExploration KarstLink for Obsidian

A desktop plugin for local review of cave systems, underground cavities and entrances. This experimental exporter implements the same small [KarstLink vocabulary subset](https://ontology.uis-speleo.org/example/) as the [Python tool](../docs/karstlink.md). Neither Python nor a server is required to use the plugin.

## Install

Unpack the plugin folder into your vault’s .obsidian/plugins directory. Confirm that openexploration-karstlink contains main.js, manifest.json and styles.css. Restart Obsidian and enable **OpenExploration KarstLink** in Settings → Community plugins. Changes to plugin files can sync with a shared vault. To remove it, disable the plugin and remove its folder. It stores no decisions in the vault.

## Export a model for Blender or Godot

1. Run **Open 3D survey viewer**. Choose **Try LRUD demo** for a fictional example or open an authorised local TML. Select one start. Save or apply any LRUD changes first. Each independent start has its own origin.
2. Choose **Export 3D**. GLB is the default. The .gltf alternative embeds its buffer as a data URI. Either file works alone. **Both formats** writes two copies of the same model. Import only one of them into a project.
3. Choose layers. The interpolated surface includes only spans between usable sections. An optional orange centreline is drawn as separate 3.5 cm radius guide tubes. LRUD inputs can be shown as separate 6 cm radius markers. These display sizes have no survey meaning. Viewport zoom, rotation and layer toggles do not affect export.
4. Without complete adjacent LRUD measurements the default is a centreline guide. To explore an assumed profile, first apply **Hypothetical preview**. The export then requires specific confirmation. Assumed walls are orange and labelled HYPOTHETICAL in the filename, scene and node. They cannot be exported as sample markers. Never treat either surface as a measured wall, clearance or navigation aid.
5. Check the contents and approve the local export. The result shows a new directory under your operating system home directory, outside this vault. Check whether it syncs. Relative geometry can identify a cave. The plugin does not upload the files, grant redistribution rights or modify RDF permissions. No geographic origin, survey filename, raw TML, comments or vault paths are included.

### Open the model

* Blender — File → Import → glTF 2.0. Keep default scale. The imported plan uses X east, Y magnetic north and Z up. The Outliner separates the walls, survey guide and sample markers. Choose Material Preview to see their colours.
* Godot 4 — Copy one model into your project, wait for import and instantiate the scene. The model uses X east, Y up and negative Z magnetic north. Inspect child meshes separately. No camera, lights, collision or navigation mesh is generated. Add scene lighting or use the editor preview.

Both outputs use metre units, a right-handed frame and double-sided materials. The selected survey start is local zero. GLB positions use 32-bit floats. Open ends, missing cross-sections, unplaced legs, closure residuals and branch gaps receive no artificial wall triangles. The mesh is not watertight.

### Speleonaut candidate manifest

Enable **Speleonaut prototype JSON** to include a .scene.json file alongside the chosen model. This optional openexploration.gltf/1 manifest adds file digests, evidence labels, layer roles and triangle counts, local station positions and IDs, legs, closure residuals, relevant LRUD dimensions and section sources. When walls are present it includes the open-leg list and a zero-based triangle range per span in the original wall primitive. Check the file digest before matching indices. A 3D importer may reorder triangles or change vertex precision. Keep this manifest as source evidence outside the game if it is not cleared for distribution. It is a proposed interchange boundary. No running Speleonaut integration is included.

## Reconstruct LRUD passages

Open **Open 3D survey viewer** and choose **Try LRUD demo**. The fictional example has varying asymmetric sections, branches, a missing section and a closure. Switch between LRUD surfaces, Sections only and Centreline only. Hide the centreline to inspect the interpolated model. Orbit and zoom with the same controls as the line viewer.

**Working with your own surveys**

1. Choose a TML archive and a start. The section counter shows how much can be reconstructed. White points mark LRUD inputs. Curves between them and surfaces between stations are estimates. An open leg has no reconstructed wall.
2. Select a station. In the inspector, enter four positive distances in metres from the station to the left, right, ceiling and floor. Look along the incoming magnetic bearing. A start uses its sole outgoing leg. Only enter measurements matching this convention. Zero, missing, non-finite and negative values cannot define a complete section.
3. **Save locally** stores a separate override in this device's Obsidian vault storage, keyed to the exact archive bytes and station ID. Identical copies share entries. Editing an archive produces a new key. Clearing local application data may erase entries. **Clear local LRUD** restores the source values. No TML file changes. On hosts without the local storage API, **Apply for session** is temporary. The demo always uses temporary entries. Save before changing stations.
4. If measured dimensions are unavailable, **Hypothetical preview** lets you specify an assumed profile in metres. Choose **Show assumed profile** to apply it to the entire current start, including stations that have measurements. Amber surfaces, dashed sections and a watermark identify this mode. Switch back to restore measured inputs. Preview assumptions never populate the local measurement store.

**Model limits**

The parser accepts complete positive Left, Right, Up and Down fields on VERTICAL profiles. A section is composed of four quarter ellipses with 16 vertices in a vertical plane. Only adjacent usable sections on the survey tree are joined. Missing or vertical bearings, junction departures, reversals and section planes crossing their neighbours leave gaps. Different starts and closure residuals never generate surfaces between them. The viewer does not detect every possible collision or measure the true wall between shots. No caps are added. The model is unsuitable for navigation, clearance decisions, dive planning or volume estimates.

**Speleonaut prototype**

Run **node survey-demo.cjs --passage** to generate the fictional openexploration.passage/1 scene. It nests a centreline with local magnetic axes in metres. Section records include station ID, facing azimuth in degrees, LRUD in metres, source and first vertex index. Each ring starts at right and proceeds toward up. The interpolation layer holds vertices, zero-based triangles and station pairs. Gaps carry reasons. All inputs in the demonstration are synthetic. Keep this evidence boundary intact in a viewer. Never close open ends automatically or turn interpolated walls into observations. Use Export 3D for reviewed local model files. The original passage JSON command generates fictional geometry only.

## Explore a TML survey in 3D

Run **Open 3D survey viewer** from the command palette. Choose a local archive, or right-click an indexed TML file to open it directly. In the map and relationship graph, **3D survey** opens a single linked TML or offers the library. The library includes visible indexed TML files and direct files in the vault's **3 - Files** folder. Opening the viewer closes any review session. No survey is uploaded or rewritten.

* Drag to orbit, Shift-drag to pan and scroll to zoom. With the viewport focused, arrow keys orbit and + or − zoom. **Fit** restores the full survey. **Plan** looks down with magnetic north up. **Profile** shows magnetic east horizontally and elevation vertically. **3D** restores the oblique view. Projection is orthographic with equal horizontal and vertical scales.
* Choose a station or click a leg to inspect its endpoint. Follow the arrow buttons through the survey tree. **Centre station** recentres the view. Green to violet indicates increasing recorded depth within this start. Station labels are thinned to avoid overlap.
* Each start has a separate coordinate frame and selector. The display reconstructs an unadjusted centreline. A dashed orange closure marks the difference between two endpoint positions. It contributes no measured length. Use the closure menu to inspect residuals. Overlap on screen does not imply a physical join. This is not a passage model, navigation tool or dive plan.

### Reconstruction assumptions

Version 0.5 supports the observed metre and magnetic subset of CaveFile ZIP archives containing one Data.xml member. File and expanded XML limits are each 4 MiB, with up to 5,000 survey rows. START defines local zero. REAL connects FromID to ID regardless of file order. Depth is positive down. For measured slope length L and change in station depth d, horizontal length is sqrt(L² − d²). Azimut is read clockwise in degrees from magnetic north. No declination, elevation datum, closure adjustment, widths or passage surfaces are inferred.

The station depth controls elevation. DepthIn overrides are not interpreted and non-sentinel values are flagged. Nonzero inclinations, impossible lengths, excluded rows and unreachable descendants are skipped. CLOSURE rows only produce residuals when both endpoints are placed under the same start and the closure length is zero. Counts of exceptions cover the entire archive. Different starts cannot be overlaid without a reviewed transform.

### Speleonaut development fixture

Run **node survey-demo.cjs** to print a fictional openexploration.centreline/1 scene. Each start has a separate local frame in metres with axes magnetic east, magnetic north and up. Station XYZ is relative to that start, while depth retains the recorded value. Each leg is a directed pair of station IDs. Closure residuals are separate evidence. Never join them into the measured geometry. The synthetic test checks 45 known stations, 44 legs and one deliberately offset closure. It checks coordinate errors below 1e-8 m for the generated fixture, not field accuracy.

This is a proposed interface, with no running Speleonaut integration or real-data scene export. A later reviewed derivative needs source rights, provenance, uncertainty, instrument corrections, magnetic reference, date, and a documented transform into the viewer's frame. The current viewer does not register a TML against KML or the geographic map.

## Map nearby caves and surveys

Open a saved cave record and run **Explore nearby caves and surveys**. You can also right-click a public folder or choose **Map** in the relationship explorer. All processing stays on the desktop. The view uses a north-up distance grid and requests no external map tiles. Coordinates can be sensitive even when export is blocked. Check your screen before presenting or capturing it.

* Search by name, alias or ID. The red centre is the selected record. The two rings mark half and all of the search radius. Use + and − to change the radius from 25 m to 500 km. Drag to move the view. Recenter restores the selected origin. Panning leaves the search radius anchored to that origin.
* Choose a marker or nearby record to centre on it. Use Back to return. The list also provides access to coincident markers. **Linked** includes records outside the radius and records with no position. Map checkboxes control the drawing only. Recorded links, explicit possibilities and shared-name leads have separate controls. Proximity creates no relationship.
* **Geometry sources** finds records with linked KML, GPX or GeoJSON. Select a file in the local geometry menu to read it. **Fit geometry** sets the radius to show the file around the origin. If the note has no coordinates, the first geometry vertex becomes the labelled fallback origin. Check the source before interpreting any trace. A track may be on the surface. No lines between records represent measured passages.
* Link a file under a Maps or Survey heading, or in experiences.surveys. The viewer reads one selected Obsidian-indexed file at a time. It supports KML points, LineStrings and gx tracks, GPX waypoints, routes and track segments, and GeoJSON points and lines in WGS84 longitude/latitude. Incomplete KML lines are skipped. External links, network layers, polygons, compressed archives and TML shot reconstruction are outside the geographic layer. Use the separate 3D viewer for TML. The limit is 4 MiB and 50,000 vertices per file.
* Use **Relationships** for other attachments and **Refresh** to reread notes. No local map state is saved or added to RDF. Distances are approximate surface distances on a sphere. This view is unsuitable for navigation, dive planning or assessing safe access.

## Proposed Speleonaut plan interface

The [Speleonaut handoff](https://github.com/twosharprocks/Speleonaut/blob/main/docs/RESUME.md) calls for separating observations, models and inferred links. This plugin implements a candidate 2D data boundary, with no runtime dependency on a viewer. Run **node plan-demo.cjs** for a wholly synthetic example. It has five independent polylines, including a deliberate gap. It accepts no vault input.

The openexploration.plan/1 object uses local east and north in metres, projected from the selected origin using a spherical azimuthal equidistant projection with radius 6,371,008.8 m. The origin is local zero. Distances are preserved from the origin, with increasing transverse distortion at greater distances. No absolute coordinates, filenames, note IDs, edges, inferred joins, widths, walls or depths are included. A null vertical frame means unknown. Never fill it using a constant dive depth. A consuming viewer should keep segments separate, label the evidence and avoid welding endpoints. These dimensions alone cannot generate a surveyed 3D cave.

The plugin keeps real plans in memory. Even relative geometry can identify a site. A future interchange process needs reviewed rights, licence, attribution, intended audience, version, accuracy, source frame and anchor controls before distribution. There is no real-data scene export or approved Speleonaut API here.

## Explore cave relationships

From a saved cave note, open the command palette and choose **Explore cave relationships**. Alternatively, right-click a public folder or select **Explore** from review. Entering the explorer clears pending export selections. The graph uses saved records in one folder. Refresh after editing.

Search by name, alias, system label or ID. Use the menu to browse systems, entrances, maps and surveys, possibilities or shared names. Select a card to centre the graph on it. Use Back to retrace your steps. Each card shows the source of its relationship. Up to six neighbours appear per page.

| Display | Meaning |
| --- | --- |
| Solid green | Recorded parent, component, entrance, related system or companion record. Links are navigable in both directions. |
| Solid blue | Local survey notes or map files. Select a file to open it in an Obsidian tab if a viewer is available. |
| Dashed orange | A possible connection explicitly saved in the metadata editor. |
| Dotted purple | A research lead based only on matching system name and region, with no other direct relationship indexed. |

To record a hypothesis, choose **Edit metadata**, search under **Possible connections**, select the target, preview and save. This stores its ID under relationships.potential_connections on the current note. The reverse view is computed. No reciprocal edit, physical connection or safe route is implied. The explorer never infers links from coordinates. Neither leads nor hypotheses are included in the KarstLink RDF export.

Survey sources include experiences.surveys, local links under Maps and Survey headings and supported survey filenames. Place a local wikilink under a Survey heading to add a reference. The explorer skips external URLs, inaccessible paths and ambiguous filenames. A missing reference count is a prompt to check the note. It does not establish that the survey is missing. Legacy wikilinks and companion records can be explored without rewriting them. Private folders and hidden records stay excluded.

## Edit a record

1. Open a saved note and choose **Edit current record metadata** from the command palette, or choose **Edit metadata** on a review card. Visible version 1 records with unique IDs can be edited. IDs stay fixed.
2. Choose a classification. Website categories, legacy properties and other notes remain unchanged. For an entrance, find its parent cavity or cave system by title or ID. Select a result to replace the parent or add a component, entrance or related system. The picker stores IDs from this folder. Use the remove button to unlink a record. Check connections against evidence. Reciprocal links are never added automatically.
3. Enter a public contributor credit and HTTPS licence URL when known. Leave redistribution on hold until rights are confirmed. Location disclosure is a separate field. Coordinates remain excluded from this exporter.
4. Choose **Preview changes** to compare old and new values. Go back to revise or cancel. Confirm rights when prompted and choose **Save metadata**. This updates one note and clears export selections. Export still requires a separate review.

Rescan if a note changes during editing. The editor supports the standard block-style sections in the template. Complex YAML, private records, duplicates and unversioned originals are protected. Normal vault sync and publishing rules still apply.

## Review

1. Save edits. Press Ctrl+P on Windows or Cmd+P on macOS and search for **KarstLink**. **Validate current record** checks the saved note in the context of its folder. **Review and export published records** scans the immediate Markdown files in **1 - Published**. For another folder, right-click it in the file explorer and choose **Review KarstLink records**.
2. Filter by status or search by filename, title or ID. **Open note** closes the session. Choose **Edit metadata** to update the exchange fields in the [schema](../docs/karstlink.md#note-structure). **Copy a new record ID** is for genuinely new features. Keep assigned IDs stable. Leave protected records alone.
3. A hold is normal. Never change permissions just to clear warnings. Confirm rights, public attribution and sensitivity before setting permissions.redistribution to allow, permissions.licence to a canonical HTTPS URL and provenance.contributor to a publishable credit. Each entrance needs relationships.part_of set to the ID of a cavity in the same folder. Include both separately.
4. Select each eligible record individually. Use **Selected** to see selections even when a search previously hid them. **Review export** shows exactly which records were chosen. Check that titles, IDs, parent relationships and credits are safe to disclose. Enter a stable HTTPS namespace under your control ending in a slash. No domain is preselected or contacted.
5. **Export locally** rechecks the folder and writes catalog.ttl and catalog.jsonld into a new KarstLink folder in your operating system home directory, outside the current vault. The result displays the exact path. Check whether that directory is synced or backed up. The plugin never sends files anywhere. Review both files before distributing them.

Closing, rescanning or a failed final validation clears approvals. The plugin reads saved Markdown from disk, including the body for change detection. Only the ID, title, class, credit, licence and approved entrance relationship enter the graph. The plugin ignores location fields even when sharing is allowed. No body text, survey files, partner IDs or attachments are copied. These checks do not replace sensitive-site review.

## Try the fictional records

Use a separate test vault. Copy the supplied three demo notes into a normal subfolder. Right-click the folder to review, select all three individually and enter https://example.org/openexploration/ for this test only. Expect 19 RDF statements per format. Editing a saved note after selection should block export. The licence and namespace in the demo are fictional.

## Scope and development

Folder checks cannot detect duplicates elsewhere. Hidden paths, private and unpublished folders, templates and explicitly private records are excluded. Ambiguous YAML is blocked. A malformed file may appear by filename for repair. The plugin does not verify land access, licensing rights, physical connections or full ontology conformance. There is no automatic publication or partner import.

Use Node 24 and npm 11 in this directory. Run the following commands.

~~~sh
npm ci --ignore-scripts
npm run build
npm test
~~~

Tests exercise the packaged entry point with a simulated Obsidian host. For an independent graph comparison, install the Python project with its karstlink extra and run python parity.py. For distribution include the three plugin files, the repository LICENSE and node_modules/yaml/LICENSE as YAML-LICENSE.txt. The MIT licence covers code only.
