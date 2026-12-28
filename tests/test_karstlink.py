import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

try:
    from caveflow import karstlink as kl
except ModuleNotFoundError as exc:
    if exc.name not in {"rdflib", "yaml"}:
        raise
    raise unittest.SkipTest("install the karstlink extra") from exc


class KarstLinkTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.notes = self.root / "notes"
        self.review = self.root / "review.csv"
        self.out = self.root / "result"
        self.base = "https://example.org/demo/"
        kl.example(self.notes)

    def approve(self, ids=None):
        kl.audit(self.notes, self.review)
        with self.review.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.reader(stream))
        for row in rows[1:]:
            if ids is None or row[0] in ids:
                row[-1] = "include"
        with self.review.open("w", encoding="utf-8", newline="") as stream:
            csv.writer(stream).writerows(rows)

    def run_export(self):
        kl.export(self.notes, self.review, self.base, self.out)

    def test_graph(self):
        p = self.notes / "demo-01.md"
        p.write_text(p.read_text().replace("schema_version:", "latitude: 1.5\nlongitude: 2.5\n"
                                          "aliases: [secret]\nschema_version:") + "private body\n")
        self.approve()
        self.run_export()
        a = kl.Graph().parse(self.out / "catalog.ttl", format="turtle")
        b = kl.Graph().parse(self.out / "catalog.jsonld", format="json-ld")
        self.assertEqual(set(a), set(b))
        self.assertEqual(len(a), 19)
        self.assertEqual(len(set(a.subjects(kl.KL.pointType, kl.KL.entry))), 2)
        self.assertEqual(set(a.objects(None, kl.KL.relatedToUndergroundCavity)),
                         {kl.URIRef(self.base + "demo-01")})
        self.assertEqual(len(set(a.subjects(kl.RDF.type, kl.KL.UndergroundCavity))), 1)
        for path in self.out.iterdir():
            self.assertNotRegex(path.read_text(encoding="utf8"), "secret|private body|latitude|longitude")
        with self.assertRaises(FileExistsError):
            self.run_export()

    def test_hold_and_private(self):
        p = self.notes / "demo-01.md"
        p.write_text(p.read_text().replace("redistribution: allow", "redistribution: hold"))
        other = self.notes / "demo-02.md"
        other.write_text(other.read_text().replace("id: demo-02", "privacy: private\nid: demo-02"))
        self.approve()
        self.assertNotIn("East test point", self.review.read_text())
        with self.assertRaises(ValueError):
            self.run_export()
        self.assertFalse(self.out.exists())

    def test_unapproved_parent(self):
        self.approve(["demo-02"])
        with self.assertRaisesRegex(ValueError, "parent"):
            self.run_export()
        self.assertFalse(self.out.exists())

    def test_changed_note(self):
        self.approve()
        with (self.notes / "demo-01.md").open("a") as stream:
            stream.write("amendment\n")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.run_export()

    def test_no_default_release(self):
        self.approve([])
        with self.assertRaisesRegex(ValueError, "no explicitly"):
            self.run_export()

    def test_duplicate_identity(self):
        (self.notes / "duplicate.md").write_bytes((self.notes / "demo-01.md").read_bytes())
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.approve()

    def test_yaml_rejections(self):
        for input_yaml in ["id: a\nid: b", "n: &x text\nm: *x", "!!python/object:object {}"]:
            with self.subTest(input_yaml=input_yaml):
                with self.assertRaises((ValueError, kl.yaml.YAMLError)):
                    kl.read_note(("---\n" + input_yaml + "\n---\n").encode())

    def test_nested_notes_are_ignored(self):
        kl.example(self.notes / "drafts")
        records, _ = kl.scan(self.notes)
        self.assertEqual(len(records), 3)

    def test_parent_segments_in_folder(self):
        records, _ = kl.scan(self.notes / ".." / self.notes.name)
        self.assertEqual(len(records), 3)
        private = self.root / "2 - Unpublished"
        kl.example(private)
        with self.assertRaises(ValueError):
            kl.scan(self.notes / ".." / private.name)
