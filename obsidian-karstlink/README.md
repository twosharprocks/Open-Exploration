# OpenExploration KarstLink for Obsidian

A desktop plugin for local review of cave systems, underground cavities and entrances. This experimental exporter implements the same small [KarstLink vocabulary subset](https://ontology.uis-speleo.org/example/) as the [Python tool](../docs/karstlink.md). Neither Python nor a server is required to use the plugin.

## Install

Unpack the plugin folder into your vault’s .obsidian/plugins directory. Confirm that openexploration-karstlink contains main.js, manifest.json and styles.css. Restart Obsidian and enable **OpenExploration KarstLink** in Settings → Community plugins. Changes to plugin files can sync with a shared vault. To remove it, disable the plugin and remove its folder. It stores no decisions in the vault.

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
