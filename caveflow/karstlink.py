"""Offline, explicitly reviewed Obsidian frontmatter to KarstLink RDF."""
from __future__ import annotations

import argparse
import csv
import hashlib
from pathlib import Path
import re
from urllib.parse import urlsplit
from uuid import uuid4

import yaml
from rdflib import DCTERMS, Graph, Literal, Namespace, RDF, RDFS, URIRef

KL = Namespace("https://ontology.uis-speleo.org/ontology/#")
GEO = Namespace("http://www.w3.org/2003/01/geo/wgs84_pos#")
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}")
KINDS = {"underground_cavity", "cave_system", "entrance"}
COLUMNS = ["id", "title", "entity_type", "reason", "sha256", "decision"]


class StrictLoader(yaml.SafeLoader):
    """Reject duplicate keys, merge keys, and references to other YAML nodes."""

    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise ValueError("YAML aliases are unsupported")
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        keys = set()
        for key, _ in node.value:
            name = self.construct_object(key)
            if not isinstance(name, str) or name in keys:
                raise ValueError("ambiguous YAML property")
            keys.add(name)
        return super().construct_mapping(node, deep)


def prop_map(note, key):
    value = note.get(key)
    return value if isinstance(value, dict) else {}


def clean(value):
    return (isinstance(value, str) and 0 < len(value.strip()) <= 300
            and all(c.isprintable() for c in value)
            and not any(x in value.lower() for x in ("[[", "]]", "://", "<", ">", "\\")))


def https(value):
    if not isinstance(value, str) or not re.fullmatch(r"https://[A-Za-z0-9._~:/%-]+", value):
        return False
    url = urlsplit(value)
    return bool(url.hostname) and not url.query and not url.fragment


def read_note(data):
    text = data.decode("utf-8-sig").replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return {}
    header, end, _ = text[4:].partition("\n---\n")
    if not end or len(header) > 131072:
        raise ValueError("missing or oversized YAML header")
    note = yaml.load(header, Loader=StrictLoader)
    if not isinstance(note, dict):
        raise ValueError("invalid frontmatter")
    return note


def reasons(note):
    problems = []
    if type(note.get("schema_version")) is not int or note["schema_version"] != 1:
        problems.append("schema")
    if not TOKEN.fullmatch(str(note.get("id") or "")) or not isinstance(note.get("id"), str):
        problems.append("id")
    if note.get("entity_type") not in KINDS:
        problems.append("type")
    if not clean(note.get("title")):
        problems.append("title")
    if note.get("privacy", "public") != "public" or note.get("private", False) is not False:
        problems.append("private")
    permissions = prop_map(note, "permissions")
    if permissions.get("redistribution") != "allow":
        problems.append("hold")
    if not https(permissions.get("licence")):
        problems.append("licence")
    if not clean(prop_map(note, "provenance").get("contributor")):
        problems.append("credit")
    if note.get("entity_type") == "entrance":
        parent = prop_map(note, "relationships").get("part_of")
        if not isinstance(parent, str) or not TOKEN.fullmatch(parent):
            problems.append("parent ID")
    return problems


def scan(folder):
    """One deliberately selected folder. Never recurse into the rest of a vault."""
    records = {}
    rows = []
    if (folder.is_symlink() or not folder.is_dir() or (folder / ".obsidian").exists()
            or any(p.startswith(".") or "unpublished" in p.lower() or "private" in p.lower()
                   for p in folder.resolve().parts[1:])):
        raise ValueError("select a public notes folder, not a vault root")
    for path in sorted(folder.glob("*.md")):
        if path.is_symlink() or path.resolve().parent != folder.resolve():
            raise ValueError("linked note")
        if (path.name.startswith(".") or "private" in path.stem.lower()
                or path.name.lower().startswith("template - ")):
            continue
        raw = path.read_bytes()
        note = read_note(raw)
        if not note:
            continue
        digest = hashlib.sha256(raw).hexdigest()
        why = reasons(note)
        key = note.get("id")
        if isinstance(key, str) and TOKEN.fullmatch(key):
            if key in records:
                raise ValueError("duplicate local ID")
            records[key] = (digest, note)
        if "private" in why:
            continue
        rows.append([key, note.get("title"), note.get("entity_type"), ", ".join(why),
                     digest, "hold" if why else "review"])
    return records, rows


def safe_cell(value):
    text = str(value or "").strip()
    return "'" + text if text.startswith(("=", "+", "-", "@")) else text


def audit(folder, output):
    _, rows = scan(folder)
    with output.open("x", newline="", encoding="utf-8-sig") as stream:
        writer = csv.writer(stream)
        writer.writerow(COLUMNS)
        writer.writerows([safe_cell(v) for v in row] for row in rows)
    print(f"{len(rows)} notes reviewed locally. {sum(not r[3] for r in rows)} eligible. No RDF written.")


def select(folder, review):
    records, _ = scan(folder)
    chosen = {}
    with review.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != COLUMNS:
            raise ValueError("use a fresh review file")
        for row in reader:
            if row["decision"] != "include":
                continue
            key = row["id"]
            if key not in records or key in chosen:
                raise ValueError("missing or repeated selection")
            digest, note = records[key]
            if digest != row["sha256"] or reasons(note):
                raise ValueError("changed or ineligible selection")
            chosen[key] = note
    if not chosen:
        raise ValueError("no explicitly included records")
    return chosen


def build(chosen, base):
    if not https(base) or not base.endswith("/"):
        raise ValueError("base must be an HTTPS namespace ending in /")
    graph = Graph()
    graph.bind("kl", KL)
    graph.bind("geo", GEO)
    for key, note in chosen.items():
        if key != note.get("id") or reasons(note):
            raise ValueError("ineligible record")
        node = URIRef(base + key)
        graph.add((node, RDFS.label, Literal(note["title"])))
        graph.add((node, DCTERMS.identifier, Literal(key)))
        graph.add((node, DCTERMS.license, URIRef(note["permissions"]["licence"])))
        graph.add((node, DCTERMS.creator, Literal(note["provenance"]["contributor"])))
        if note["entity_type"] == "entrance":
            parent = note["relationships"]["part_of"]
            if chosen.get(parent, {}).get("entity_type") not in {"underground_cavity", "cave_system"}:
                raise ValueError("each entrance needs its selected parent cavity")
            graph.add((node, RDF.type, GEO.Point))
            graph.add((node, KL.pointType, KL.entry))
            graph.add((node, KL.relatedToUndergroundCavity, URIRef(base + parent)))
        else:
            graph.add((node, RDF.type, KL.UndergroundCavity))
    return graph


def export(folder, review, base, output):
    graph = build(select(folder, review), base)
    files = {}
    for name, fmt in (("catalog.ttl", "turtle"), ("catalog.jsonld", "json-ld")):
        data = graph.serialize(format=fmt)
        if set(Graph().parse(data=data, format=fmt)) != set(graph):
            raise ValueError("RDF round-trip failed")
        files[name] = data
    output.mkdir(exist_ok=False)
    for name, data in files.items():
        with (output / name).open("x", encoding="utf8") as stream:
            stream.write(data)
    print(f"{len(graph)} triples written in two formats. No upload.")


def example(folder):
    """Create new synthetic notes outside the user's vault."""
    folder.mkdir(exist_ok=False)
    for key, name, kind in (("demo-01", "Lantern test", "cave_system"),
                            ("demo-02", "East test point", "entrance"),
                            ("demo-03", "West test point", "entrance")):
        note = {
            "schema_version": 1, "id": key, "title": name, "entity_type": kind,
            "relationships": {"part_of": "demo-01" if kind == "entrance" else None},
            "provenance": {"contributor": "Synthetic example"},
            "permissions": {"location_disclosure": "withhold", "redistribution": "allow",
                            "licence": "https://example.org/synthetic-terms/"},
        }
        with (folder / (key + ".md")).open("x", encoding="utf8") as stream:
            stream.write("---\n" + yaml.safe_dump(note, sort_keys=False) + "---\n")
    print("Three fictional notes created. Use only for local testing.")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    sub.add_parser("new-id")
    sub.add_parser("example").add_argument("folder", type=Path)
    for command in ("audit", "export"):
        p = sub.add_parser(command)
        p.add_argument("folder", type=Path)
        p.add_argument("review", type=Path)
        if command == "export":
            p.add_argument("output", type=Path)
            p.add_argument("--base", required=True)
    a = cli.parse_args()
    try:
        if a.command == "new-id":
            print("ci-" + uuid4().hex)
        elif a.command == "example":
            example(a.folder)
        elif a.command == "audit":
            audit(a.folder, a.review)
        else:
            export(a.folder, a.review, a.base, a.output)
    except (ValueError, OSError, yaml.YAMLError, TypeError, RecursionError) as error:
        cli.error(str(error) if type(error) is ValueError else "invalid input or unavailable file")


if __name__ == "__main__":
    main()
