"""Compare the native module's two graph formats with the CLI on synthetic input."""
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess

from rdflib import Graph
from caveflow.karstlink import example, scan, build

base = 'https://example.org/openexploration/'
script = """
const k=require('./core'), fs=require('fs')
k.scan(process.argv[1],'demo').then(rows=>{
  const selection=new Map(rows.map(r=>[r.file,r.hash]))
  const files=k.graph(k.select(rows,selection),process.argv[2])
  for(const [key,val] of Object.entries(files))
    fs.writeFileSync(process.argv[1]+'/'+key,val,{flag:'wx'})
})
"""
with TemporaryDirectory() as name:
    folder = Path(name) / 'demo'
    example(folder)
    records, _ = scan(folder)
    expected = set(build({key: note for key, (_, note) in records.items()}, base))
    subprocess.run(['node', '-e', script, name, base], cwd=Path(__file__).parent, check=True)
    for filename, fmt in [('catalog.ttl', 'turtle'), ('catalog.jsonld', 'json-ld')]:
        actual = Graph().parse(Path(name) / filename, format=fmt)
        assert len(expected) == 19 and set(actual) == expected
        print(filename, 'matches all 19 statements')
