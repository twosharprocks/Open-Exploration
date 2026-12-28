# Obsidian to KarstLink

For validation, review and export directly in Obsidian, see the [native desktop plugin](../obsidian-karstlink/README.md).

## Python command line

This experimental, offline command reads Markdown files from one selected folder. It writes a small RDF graph in Turtle and JSON-LD. It does not install an Obsidian plugin, read the vault configuration, follow links, contact a service or upload records. It leaves your notes alone.

Use Python 3.11 or later. In a checkout of this branch, run the following from an activated virtual environment.

~~~sh
python -m pip install ".[karstlink]"
obsidian-karstlink example demo-notes
obsidian-karstlink audit demo-notes demo-review.csv
~~~

Open the CSV locally. Check the three fictional rows and change their decision column from review to include. Preserve the header, IDs and SHA-256 strings. Save as UTF-8 comma-separated text. Then run the following.

~~~sh
obsidian-karstlink export demo-notes demo-review.csv demo-graph --base https://example.org/demo/
~~~

The output directory must be new. Look in catalog.ttl and catalog.jsonld. Both contain the same 19 statements about one fictional cavity and two separately identified entrances. The example licence and namespace are placeholders. The example makes no claim about passage connectivity.

## Note structure

Use YAML frontmatter at the very start of each file. Nested properties can be edited in [Obsidian Source mode](https://help.obsidian.md/properties). Use a different stable ID for every distinct feature. Generate an ID with the following command and paste it into the id property once.

~~~sh
obsidian-karstlink new-id
~~~

~~~yaml
---
schema_version: 1
id: demo-system
title: Lantern test system
entity_type: cave_system
aliases: []
identifiers:
  asf:
  grottocenter_cave:
  grottocenter_entrance:
  divers_atlas:
relationships:
  part_of:
  components: []
  entrances: []
  related_systems: []
provenance:
  contributor:
  sources: []
  verified_date:
permissions:
  licence:
  location_disclosure: withhold
  redistribution: hold
experiences:
  surveys: []
  models: []
  speleonaut: []
---
~~~

## Review a real collection

1. Work with a dedicated folder containing only notes you are entitled to review. Do not select a vault root. Only immediate Markdown files are read. Keep reviews outside public directories. Review files contain local titles, IDs and hashes.
2. Check the entity type. The supported types are underground_cavity, cave_system and entrance. For an entrance, relationships.part_of must be the parent cavity's stable ID. A link or similar name is insufficient. Select the parent in the same review.
3. Keep redistribution on hold until the contributor, rights, intended audience and release scope are confirmed. For authorised records only, use the exact string allow, an HTTPS licence URL in permissions.licence and a publishable credit in provenance.contributor. Use an uncomplicated HTTPS URL without a query or fragment. Publishing a note elsewhere does not grant permission.
4. Run audit using a new review filename. Check the actual note, including whether its title, credit or ID discloses a sensitive place. A blank reason indicates a candidate for review. Change only the decisions you approve to include. Do not edit hashes. The local checklist records intent, not a cryptographic signature or evidence of ownership.
5. Run export with a stable HTTPS base under your control ending in a slash. Make sure the final IDs can remain stable even if a page is renamed. Review the generated graph before distributing anything. If any selected note changes, audit and review again.

Duplicate IDs, ambiguous YAML and missing approved parents block export. The audit skips obvious private paths and explicit private markers. These checks cannot infer sensitive information from free text. Keep private files and untrusted notes outside the input folder.

## Scope and evidence

The exporter emits only the local ID, title, entity type, licence, credit and the approved entrance-to-cavity relationship. Both cavity types use the KarstLink UndergroundCavity class. Each entrance is a WGS84 Point tagged as an entry. The graph intentionally contains no coordinates even if location disclosure is allowed. The program never copies the note body, filenames, aliases, survey measurements, external links, service identifiers or attachments. Other schema fields are reserved for later review.

This is a linked-data prototype. It is not a Grottocenter CSV uploader and does not claim full KarstLink validation. RDFLib parses both outputs back into triples and compares them before writing. Compare the [KarstLink example](https://ontology.uis-speleo.org/example/), [exchange guide](https://ontology.uis-speleo.org/howto/) and [ontology snapshot](https://github.com/GrottoCenter/Karstlink-ontology/blob/06b03cb9f16c1e6ec08cebbc15056d68a0b2ceaa/ontology/karstlink.owl.ttl).

For development, install the extra above and run the synthetic checks.

~~~sh
python -m unittest discover -s tests -p test_karstlink.py -v
~~~

The project MIT licence covers the exporter code. Every dataset has its own rights and disclosure decisions.
