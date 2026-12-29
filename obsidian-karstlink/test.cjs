const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs/promises')
const os = require('node:os')
const path = require('node:path')
const { JSDOM } = require('jsdom')
const {
  inspect,
  reconcile,
  select,
  graph,
  scan,
  save,
  safeFolder,
} = require('./core')
const base = 'https://example.org/demo/'
const note = (id = 'demo', extra = '') =>
  Buffer.from(`---
schema_version: 1
id: ${id}
title: Lantern "Test" Å
entity_type: ${id === 'demo' ? 'cave_system' : 'entrance'}
relationships:
  part_of: demo
permissions:
  redistribution: allow
  licence: https://example.org/licence/
provenance:
  contributor: Synthetic author
coordinates: EXCLUDE
${extra}
---
EXCLUDE
`)
const picks = (rows) => new Map(rows.map((r) => [r.file, r.hash]))
const fixture = () => [inspect(note(), 'a'), inspect(note('east'), 'b')]
test('strict frontmatter', () => {
  for (const line of [
    'id: other',
    'x: {a: 1, a: 2}',
    'x: &a okay\ny: *a',
    '<<: {a: 3}',
    'x: !tag data',
  ])
    assert.throws(() => inspect(note('demo', line)))
})
test('private, held or missing licence', () => {
  for (const line of [
    'private: true',
    'privacy: secret',
    'publish: false',
    'draft: true',
  ])
    assert.deepEqual(reconcile([inspect(note('demo', line))]), [])
  for (const raw of [
    note().toString().replace('allow', 'hold'),
    note().toString().replace('https', 'http'),
  ])
    assert.ok(inspect(Buffer.from(raw)).issues.length)
})
test('duplicate even when second record is hidden', () => {
  const a = fixture()
  reconcile([...a, inspect(note('demo', 'private: true'), 'c')])
  assert.ok(a[0].issues.includes('Duplicate ID'))
  assert.ok(a[1].issues.includes('Parent missing or blocked'))
})
test('missing parent, empty selection and changed body', () => {
  const a = fixture()
  assert.throws(() => select(a, picks(a.slice(1))))
  assert.throws(() => select(a, new Map()))
  assert.throws(() =>
    select(
      [inspect(Buffer.concat([note(), Buffer.from('x')]), 'a')],
      picks(a.slice(0, 1)),
    ),
  )
})
test('allow-listed data only', () => {
  const a = fixture()
  const records = select(a, picks(a))
  assert.throws(() => graph(records, 'http://example.org/'))
  const files = graph(records, base)
  assert.equal(files['catalog.ttl'].trim().split('\n').length, 12)
  assert.equal(JSON.parse(files['catalog.jsonld']).length, 2)
  assert.ok(!JSON.stringify(files).includes('EXCLUDE'))
})
test('folder restrictions', () => {
  for (const folder of [
    '',
    '/',
    '..',
    'x/../y',
    '2 - Unpublished',
    'Private',
    'x/.obsidian',
    'x\\..',
  ])
    assert.ok(!safeFolder(folder))
})
async function setup(t) {
  const home = await fs.mkdtemp(path.join(os.tmpdir(), 'oe-test-'))
  t.after(() => fs.rm(home, { recursive: true, force: true }))
  const root = path.join(home, 'vault'),
    folder = '1 - Published'
  const dir = path.join(root, folder)
  await fs.mkdir(path.join(dir, 'nested'), { recursive: true })
  for (const [name, id] of [
    ['a', 'demo'],
    ['b', 'east'],
    ['nested/c', 'west'],
    ['Template - x', 'west'],
  ])
    await fs.writeFile(path.join(dir, name + '.md'), note(id))
  return { root, folder, home, dir }
}
test('only immediate notes, fresh external output', async (t) => {
  const { root, folder, home } = await setup(t)
  const rows = await scan(root, folder)
  assert.equal(rows.length, 2)
  const files = graph(select(rows, picks(rows)), base)
  await assert.rejects(save(root, files, root))
  const dest = await save(root, files, home)
  assert.notEqual(dest, await save(root, files, home))
  assert.equal(
    await fs.readFile(path.join(dest, 'catalog.ttl'), 'utf8'),
    files['catalog.ttl'],
  )
})
// Exercise the built CommonJS entry point with a small Obsidian host double.
async function ui(t, editing = false) {
  const { root, dir, home } = await setup(t)
  const { window } = new JSDOM('<body></body>')
  const doc = window.document
  t.after(() => window.close())
  class FileSystemAdapter {
    getBasePath() {
      return root
    }
  }
  class Plugin {
    commands = {}
    addCommand(cmd) {
      this.commands[cmd.id] = cmd.callback
    }
    registerEvent() {}
  }
  class Modal {
    constructor(app) {
      this.app = app
      this.contentEl = this.modalEl = doc.body
    }
    setTitle() {}
    open() {
      this.onOpen()
    }
    close() {
      this.onClose()
    }
  }
  const api = {
    Plugin,
    Modal,
    FileSystemAdapter,
    Notice: class {},
    MarkdownView: class {},
  }
  const entry = {}
  const host = (id) =>
    id === 'obsidian'
      ? api
      : id === 'os'
        ? { homedir: () => home }
        : require(id)
  new Function(
    'module',
    'require',
    await fs.readFile(path.join(__dirname, 'main.js'), 'utf8'),
  )(entry, host)
  const plugin = new entry.exports()
  plugin.app = {
    vault: {
      adapter: new FileSystemAdapter(),
      getFolderByPath: () => true,
      getFiles: () => [],
      getFileByPath: (path) => ({ path }),
      read: (file) => fs.readFile(path.join(root, file.path), 'utf8'),
      async process(file, fn) {
        const p = path.join(root, file.path)
        await fs.writeFile(p, fn(await fs.readFile(p, 'utf8')))
      },
    },
    workspace: { on() {}, iterateAllLeaves() {} },
  }
  plugin.onload()
  plugin.commands.review()
  async function wait(s) {
    for (let i = 0; i < 200; i++) {
      if (doc.body.textContent.includes(s)) return
      await new Promise((resolve) => setTimeout(resolve, 10))
    }
    assert.fail(doc.body.textContent)
  }
  await wait('2 eligible')
  const click = (s) =>
    [...doc.querySelectorAll('button')]
      .find((b) => b.textContent.includes(s))
      .click()
  if (editing) return { doc, click, wait, dir, plugin, home }
  assert.equal(doc.querySelector('.mod-cta').disabled, true)
  doc.querySelectorAll('input[type=checkbox]').forEach((box) => box.click())
  click('Review export')
  const input = doc.querySelector('input[type=url]')
  input.value = base
  input.oninput()
  return { dir, home, click, wait }
}
test('bundled modal exports approved records', async (t) => {
  const { click, wait, home } = await ui(t)
  click('Export locally')
  await wait('Exported 2 records')
  const dest = (await fs.readdir(home)).find((d) => d.startsWith('KarstLink-'))
  assert.deepEqual((await fs.readdir(path.join(home, dest))).sort(), [
    'catalog.jsonld',
    'catalog.ttl',
  ])
})
test('bundled modal stops if a note changes during review', async (t) => {
  const { click, wait, dir, home } = await ui(t)
  await fs.appendFile(path.join(dir, 'a.md'), 'changed')
  click('Export locally')
  await wait('Selection changed')
  assert.deepEqual(await fs.readdir(home), ['vault'])
})
const meta = require('./metadata')
test('patch preserves BOM, CRLF, comments, IDs and body', () => {
  const text =
    '\ufeff' +
    note()
      .toString()
      .replace('Synthetic author', ' # keep')
      .replace(/\n/g, '\r\n')
  const row = inspect(Buffer.from(text), 'a')
  const plan = meta.plan(text, row, [row], {
    'provenance.contributor': 'Test: "Writer"',
  })
  assert.equal(plan.updated.replace(' "Test: \\"Writer\\""', ''), text)
  assert.ok(plan.confirm)
})
test('relationship additions, removal and invalid parent checks', () => {
  const [a, b] = fixture()
  const draft = {
    'relationships.entrances': ['east'],
    'relationships.part_of': '',
    'relationships.components': ['east'],
  }
  const result = meta.plan(note().toString(), a, [a, b], draft)
  const rec = inspect(Buffer.from(result.updated), 'a')
  const d = meta.read(result.updated, rec)
  assert.deepEqual(d.relationships, {
    entrances: ['east'],
    components: ['east'],
    part_of: null,
  })
  for (const id of ['east', 'unknown'])
    assert.throws(() =>
      meta.plan(note('east').toString(), b, [a, b], {
        'relationships.part_of': id,
      }),
    )
})
test('private, unversioned, duplicate and stale notes cannot be edited', () => {
  const [a] = fixture()
  for (const text of [
    note('demo', 'private: true').toString(),
    note().toString().replace('schema_version: 1', ''),
    note().toString() + 'x',
  ]) {
    assert.throws(() =>
      meta.read(text, text.endsWith('x') ? a : inspect(Buffer.from(text), 'a')),
    )
  }
  reconcile([a, { ...a, file: 'other' }])
  assert.throws(() => meta.read(note().toString(), a))
})
test('sharing needs a valid licence and credit', () => {
  const [a] = fixture()
  for (const draft of [
    { 'permissions.licence': 'http://example.org/' },
    { 'provenance.contributor': '' },
    { 'permissions.redistribution': 'yes' },
  ])
    assert.throws(() => meta.plan(note().toString(), a, [a], draft))
})
test('editor previews changes, requires confirmation and saves only on request', async (t) => {
  const { doc, click, wait, dir } = await ui(t, true)
  click('Edit metadata')
  await wait('Preview changes')
  const search = doc.querySelector('[aria-label="Find Entrances"]')
  search.value = 'east'
  search.oninput()
  doc.querySelector('.oe-options button').click()
  const credit = doc.querySelector('[name="provenance.contributor"]')
  credit.value = 'Second author'
  credit.oninput()
  click('Preview changes')
  const file = path.join(dir, 'a.md')
  assert.equal(await fs.readFile(file, 'utf8'), note().toString())
  assert.equal(doc.querySelector('.mod-cta').disabled, true)
  doc.querySelector('input[type=checkbox]').click()
  click('Save metadata')
  await wait('2 eligible')
  const saved = await fs.readFile(file, 'utf8')
  assert.match(saved, /Second author/)
  assert.match(saved, /entrances: \["east"\]/)
})
test('cancel and concurrent changes leave disk intact', async (t) => {
  const { doc, click, wait, dir } = await ui(t, true)
  click('Edit metadata')
  await wait('Preview changes')
  click('Cancel')
  click('Edit metadata')
  await wait('Preview changes')
  const hold = doc.querySelector('[name="permissions.redistribution"]')
  hold.value = 'hold'
  hold.onchange()
  click('Preview changes')
  const file = path.join(dir, 'a.md')
  await fs.appendFile(file, 'concurrent')
  click('Save metadata')
  await wait('Save stopped')
  assert.equal(
    await fs.readFile(file, 'utf8'),
    note().toString() + 'concurrent',
  )
})
const network = require('./network')
function sample(name, extra = '', body = '') {
  return inspect(
    Buffer.from(
      note(name, extra)
        .toString()
        .replace('Lantern "Test" Å', name)
        .replace('part_of: demo', 'part_of: null') + body,
    ),
    'Public/' + name + '.md',
    true,
  )
}
test('bidirectional system, component, entrance and companion navigation', () => {
  const rows = [
    inspect(note(), 'Public/a.md', true),
    inspect(note('east'), 'Public/b.md', true),
    sample('alt', 'canonical_record: "[[b]]"'),
  ]
  const graph = network.build(rows)
  const parent = graph.find((r) => r.id === 'demo')
  const entrance = graph.find((r) => r.id === 'east')
  assert.equal(parent.edges.length, 1)
  assert.equal(parent.edges[0].label, 'Entrance')
  assert.deepEqual(
    entrance.edges.map((e) => e.label),
    ['Companion record', 'Parent'],
  )
})
test('leads require same region and system name and cannot replace explicit links', () => {
  const area = 'region: North\nsystem_name: Lantern'
  const a = sample('demo', area),
    b = sample('west', area),
    c = sample('south', area.replace('North', 'South'))
  assert.equal(
    network.build([a, b, c]).find((r) => r.id === 'demo').edges.length,
    1,
  )
  a.links.refs.potential_connections = ['west']
  const root = network.build([a, b, c]).find((r) => r.id === 'demo')
  assert.deepEqual(
    root.edges.map((e) => e.group),
    ['Possible'],
  )
  assert.equal(root.edges[0].to.edges[0].group, 'Possible')
  assert.ok(!JSON.stringify(graph([a], base)).includes('west'))
})
test('local maps and surveys exclude private, ambiguous, fenced and external links', () => {
  const a = sample(
    'demo',
    'experiences: {surveys: ["[[trace.tml]]"]}',
    '\n# Maps\n![map](Survey (A).jpg)\n![[hidden.pdf]]\n[[same.pdf]]\n[site](https://example.org/test.pdf)\n~~~\n[[draft.jpg]]\n~~~\n## Images\n[[photo.jpg]]',
  )
  const files = [
    'trace.tml',
    'Survey (A).jpg',
    'private/hidden.pdf',
    '1/same.pdf',
    '2/same.pdf',
    'draft.jpg',
    'photo.jpg',
  ].map((path) => ({ path }))
  const [r] = network.build([a], files)
  assert.deepEqual(
    r.edges.map((e) => e.to.path),
    ['Survey (A).jpg', 'trace.tml'],
  )
  assert.equal(r.missing, 3)
})
test('unresolved and private targets never become nodes', () => {
  const a = sample('demo'),
    b = sample('east', 'private: true')
  a.links.refs.components = ['east', '[[no such note]]', 'demo']
  const nodes = network.build([a, b])
  assert.equal(nodes.length, 1)
  assert.equal(nodes[0].edges.length, 0)
})
test('possible links survive editor save without modifying components', () => {
  const a = fixture()[0],
    b = fixture()[1]
  const result = meta.plan(note().toString(), a, [a, b], {
    'relationships.potential_connections': ['east'],
  })
  const r = inspect(Buffer.from(result.updated), 'Public/a.md', true)
  assert.deepEqual(r.links.refs.potential_connections, ['east'])
  assert.deepEqual(r.links.refs.components, [])
})
test('packaged explorer follows and returns from an entrance', async (t) => {
  const { doc, click, wait } = await ui(t, true)
  click('Explore')
  await wait('Maps & surveys')
  assert.equal(doc.querySelectorAll('svg path').length, 1)
  click('Entrance')
  await wait('Parent')
  click('← Back')
  await wait('Entrance')
  click('Possible 0')
  assert.equal(doc.querySelectorAll('.oe-node').length, 0)
  click('Review')
  await wait('2 eligible')
})
const geo = require('./geo')
const Parser = new JSDOM().window.DOMParser
test('coordinates are strict and signed', () => {
  assert.deepEqual(geo.position('138.5', '-35'), [138.5, -35])
  assert.deepEqual(geo.position(0, 0), [0, 0])
  for (const invalid of [
    [181, 1],
    [1, 91],
    [null, 3],
    ['', 0],
    ['1.0E', 1],
    [false, 1],
  ])
    assert.equal(geo.position(...invalid), null)
})
test('north, east and short paths around the antimeridian', () => {
  const north = geo.project([0, 0], [0, 1])
  assert.ok(Math.abs(north.north - 111195) < 1)
  const across = geo.project([179.99, 0], [-179.99, 0])
  assert.ok(Math.abs(across.east - 2223.9) < 1)
  assert.equal(geo.project([12, 45], [12, 45]).distance, 0)
})
test('KML omits incomplete legs and never stitches segments or loads network links', () => {
  const kml =
    '<kml xmlns="http://www.opengis.net/kml/2.2"><NetworkLink><Link><href>https://example.org/</href></Link></NetworkLink>' +
    ['0,0,5 1,1,2', '1,1', '1,2 2,3']
      .map(
        (v) => '<LineString><coordinates>' + v + '</coordinates></LineString>',
      )
      .join('') +
    '</kml>'
  const g = geo.parseGeometry('test.kml', kml, Parser)
  assert.equal(g.skipped, 1)
  assert.deepEqual(g.lines, [
    [
      [0, 0],
      [1, 1],
    ],
    [
      [1, 2],
      [2, 3],
    ],
  ])
  const scene = geo.scene([0, 0], g)
  assert.equal(scene.lines.length, 2)
  assert.equal(scene.frame.vertical, null)
  assert.equal(scene.lines[0][0].length, 2)
})
test('GPX routes, tracks and waypoints keep separate identities', () => {
  const g = geo.parseGeometry(
    'ex.gpx',
    '<gpx><wpt lat="4" lon="5"/><trk><trkseg><trkpt lat="3" lon="1"/><trkpt lat="2" lon="4"/></trkseg></trk><rte><rtept lat="1" lon="0"/><rtept lat="2" lon="1"/></rte></gpx>',
    Parser,
  )
  assert.deepEqual(g.points, [[5, 4]])
  assert.equal(g.lines.length, 2)
  assert.deepEqual(g.lines[0][0], [1, 3])
})
test('CRS84 GeoJSON collection, invalid positions and unsafe XML', () => {
  const g = geo.parseGeometry(
    'a.geojson',
    JSON.stringify({
      type: 'FeatureCollection',
      crs: { properties: { name: 'urn:ogc:def:crs:OGC:1.3:CRS84' } },
      features: [
        {
          type: 'Feature',
          geometry: {
            type: 'MultiLineString',
            coordinates: [
              [
                [0, 0],
                [1, 2],
              ],
              [
                [3, 4],
                [5, 6],
              ],
            ],
          },
        },
      ],
    }),
  )
  assert.equal(g.count, 4)
  for (const xml of [
    '<!DOCTYPE kml><kml/>',
    '<kml>',
    '<kml><Point><coordinates>10,120</coordinates></Point></kml>',
  ])
    assert.throws(() => geo.parseGeometry('a.kml', xml, Parser))
  assert.throws(() =>
    geo.parseGeometry(
      'a.geojson',
      '{"type":"Point","crs":{"name":"EPSG:3857"},"coordinates":[0,1]}',
    ),
  )
  assert.throws(() => geo.parseGeometry('a.geojson', ' '.repeat(geo.limit + 1)))
})
test('geographic details are absent from standard review and RDF', () => {
  const raw = note('demo', 'latitude: 22.09331\nlongitude: 130.00312')
  assert.ok(!inspect(raw, 'demo').links)
  const r = inspect(raw, 'demo', true)
  assert.deepEqual(r.links.point, [130.00312, 22.09331])
  assert.ok(!JSON.stringify(graph([r], base)).includes('22.09331'))
})
test('packaged map reads only a selected file, then can navigate to a neighbour', async (t) => {
  const { doc, plugin, dir, wait, click } = await ui(t, true)
  const file = { path: '1 - Published/path.geojson' }
  const vault = plugin.app.vault
  vault.getFiles = () => [file]
  vault.getFileByPath = (path) => (path === file.path ? file : { path })
  await fs.writeFile(
    path.join(dir, 'a.md'),
    note(
      'demo',
      'latitude: 1\nlongitude: 2\nexperiences: {surveys: ["[[path.geojson]]"]}',
    ),
  )
  await fs.writeFile(
    path.join(dir, 'b.md'),
    note('east', 'latitude: 1.001\nlongitude: 2'),
  )
  await fs.writeFile(
    path.join(dir, 'path.geojson'),
    '{"type":"LineString","coordinates":[[2,1],[2,1.002]]}',
  )
  let reads = 0
  const original = vault.read
  vault.read = (f) => {
    reads++
    return original(f)
  }
  plugin.app.workspace.getActiveFile = () => null
  plugin.commands.geography()
  await wait('Local only')
  assert.equal(reads, 0)
  assert.equal(doc.querySelectorAll('.oe-dot').length, 1)
  const picker = doc.querySelector('.oe-geo select')
  picker.selectedIndex = 1
  await picker.onchange()
  assert.equal(reads, 1)
  assert.equal(doc.querySelectorAll('.oe-track').length, 1)
  click('+')
  doc.querySelector('.oe-place').click()
  assert.equal(doc.querySelectorAll('.oe-track').length, 0)
  click('Relationships')
  await wait('Maps & surveys')
})
const tml = require('./tml')
const demo3 = require('./survey-demo.cjs')
test('round trip synthetic archive recovers every known 3D station and gap', () => {
  const data = tml.solve(tml.parse(tml.unpack(demo3.archive()), Parser))
  const scene = tml.scene(data.parts[0])
  assert.equal(scene.legs.length, 44)
  assert.equal(scene.closureResiduals.length, 1)
  for (const s of scene.stations) {
    const [x, y, d] = demo3.stations[s.id]
    assert.ok(Math.hypot(s.xyz[0] - x, s.xyz[1] - y, s.xyz[2] + d) < 1e-8)
  }
  assert.ok(Math.abs(scene.closureResiduals[0].error - Math.sqrt(2)) < 1e-8)
})
test('invalid archives and private paths rejected', () => {
  for (const p of [
    '../file.tml',
    'Private/data.tml',
    '2 - Unpublished/x.tml',
    'C:/a.tml',
    'file.zip',
  ])
    assert.ok(!tml.eligible(p))
  const z = demo3.archive()
  z[42] ^= 20
  assert.throws(() => tml.unpack(z))
  assert.throws(() => tml.unpack(Buffer.alloc(100)))
  const xml = tml.unpack(demo3.archive())
  for (const invalid of [
    '<!DOCTYPE CaveFile>' + xml,
    xml.replace('<unit>m', '<unit>ft'),
    xml.replace('<ID>0', '<ID>not-a-number'),
  ])
    assert.throws(() => tml.parse(invalid, Parser))
})
test('excluded legs cannot bridge missing geometry, and starts remain independent', () => {
  const [start, a, b] = demo3.rows()
  const rows = [
    b,
    { ...a, excluded: true },
    start,
    { ...start, id: 4 },
    { ...start, id: 5, from: 0, target: 4, type: 'CLOSURE' },
  ]
  const data = tml.solve(rows)
  assert.deepEqual(
    data.parts.map((p) => p.stations.length),
    [1, 1],
  )
  assert.equal(data.unresolved, 1)
  assert.equal(data.omitted, 1)
  assert.equal(data.excluded, 1)
  assert.throws(() => tml.solve([start, start]))
})
test('out of order, impossible and inclined legs', () => {
  const [start, a, b] = demo3.rows()
  const data = tml.solve([b, start, a])
  assert.deepEqual(
    data.parts[0].stations.map((s) => s.id),
    [0, 1, 2],
  )
  assert.equal(tml.solve([start, { ...a, length: 1 }, b]).omitted, 2)
  assert.equal(tml.solve([start, { ...a, inclination: 2 }, b]).omitted, 2)
})
test('packaged 3D command loads local survey, switches views and inspects branches', async (t) => {
  const { plugin, doc, dir, click, wait } = await ui(t, true)
  const folder = path.join(dir, '..', '3 - Files')
  await fs.mkdir(folder)
  await fs.writeFile(path.join(folder, 'demo.tml'), demo3.archive())
  plugin.app.workspace.getActiveFile = () => null
  plugin.commands['survey-3d']()
  await wait('Choose a TML')
  const picker = doc.querySelector('[aria-label="TML survey"]')
  picker.selectedIndex = 1
  await picker.onchange()
  assert.equal(doc.querySelectorAll('[data-leg]').length, 44)
  assert.equal(doc.querySelectorAll('[data-gap]').length, 1)
  const station = doc.querySelector('[aria-label="Station"]')
  station.value = '3'
  station.onchange()
  await wait('19 →')
  click('19 →')
  assert.equal(station.value, '19')
  const get = () => doc.querySelector('[data-leg="19"]').getAttribute('y2')
  click('Plan')
  const plan = get()
  click('Profile')
  assert.notEqual(get(), plan)
  click('3D')
  click('Centre station')
  assert.equal(
    doc.querySelector('circle[data-id="19"]').getAttribute('cx'),
    '290',
  )
})
const lrud = require('./lrud')
function straight() {
  const rows = demo3
    .rows()
    .slice(0, 4)
    .map((r) => ({
      ...r,
      az: 0,
      depth: 0,
      profile: 'VERTICAL',
      lrud: [2, 3, 4, 1],
    }))
  return tml.solve(rows).parts[0]
}
test('vertical asymmetric sections honour all four measured offsets', () => {
  const part = straight()
  const mesh = lrud.scene(part)
  const v = mesh.interpolation.vertices
  assert.deepEqual(v[0], [3, 0, 0])
  for (const [i, pt] of [
    [4, [0, 0, 4]],
    [8, [-2, 0, 0]],
    [12, [0, 0, -1]],
  ])
    assert.ok(Math.hypot(...v[i].map((x, j) => x - pt[j])) < 1e-8)
  assert.equal(mesh.interpolation.triangles.length, 96)
  assert.equal(mesh.interpolation.spans.length, 3)
  assert.equal(mesh.sections[0].source, 'TML')
  for (const face of mesh.interpolation.triangles)
    assert.ok(face.every((i) => i >= 0 && i < v.length))
})
test('partial, zero and unknown profiles are not fabricated', () => {
  for (const dims of [
    [0, 0, 0, 0],
    [null, 2, 3, 1],
    [1, -1, 3, 2],
    [NaN, 1, 1, 1],
  ]) {
    const p = straight()
    p.stations[1].lrud = dims
    const result = lrud.reconstruct(p)
    assert.deepEqual(result.spans, [{ from: 2, to: 3 }])
  }
  const p = straight()
  p.stations[1].profile = 'unknown'
  assert.equal(lrud.reconstruct(p).sections.size, 3)
})
test('fork, sharp reversal and closure do not generate a connecting surface', () => {
  const p = straight()
  p.stations[3].from = 1
  p.gaps.push({ from: 2, to: 3, error: 1 })
  assert.deepEqual(lrud.reconstruct(p).spans, [{ from: 0, to: 1 }])
  const r = straight()
  r.stations[2].az = 180
  assert.equal(lrud.reconstruct(r).spans.length, 1)
})
test('TML with LRUD round trips and separates gaps from faces', () => {
  const rows = tml.parse(tml.unpack(demo3.archive(true)), Parser)
  const mesh = lrud.scene(tml.solve(rows).parts[0])
  assert.equal(mesh.sections.length, 44)
  assert.equal(mesh.interpolation.spans.length, 33)
  assert.equal(mesh.gaps.length, 11)
  assert.equal(mesh.interpolation.triangles.length, 1056)
  assert.deepEqual(mesh.sections[0].lrud, [2.4, 3.9, 2.4, 2.5])
})
test('local readings are isolated by archive revision, with stale saves rejected', () => {
  const database = new Map()
  const app = {
    loadLocalStorage: (k) => database.get(k),
    saveLocalStorage: (k, v) => database.set(k, v),
  }
  const open = (s = 'a') => lrud.localStore(app, Buffer.from(s))
  const a = open(),
    b = open()
  a.write(1, [1, 2, 3, 4])
  assert.throws(() => b.write(2, [1, 1, 1, 1]))
  assert.deepEqual(open().values[1], [1, 2, 3, 4])
  assert.deepEqual(open('b').values, {})
  assert.throws(() => a.write(3, [0, 1, 2, 3]))
  a.write(1, null)
  assert.deepEqual(open().values, {})
})
test('packaged viewer keeps assumptions transient and session readings separate', async (t) => {
  const { plugin, doc, dir, click, wait } = await ui(t, true)
  const folder = path.join(dir, '..', '3 - Files')
  await fs.mkdir(folder)
  const original = demo3.archive()
  const file = path.join(folder, 'demo.tml')
  await fs.writeFile(file, original)
  plugin.app.workspace.getActiveFile = () => null
  plugin.commands['survey-3d']()
  await wait('Choose a TML')
  const picker = doc.querySelector('[aria-label="TML survey"]')
  picker.selectedIndex = 1
  await picker.onchange()
  const mode = doc.querySelector('[aria-label="Passage mode"]')
  assert.equal(doc.querySelectorAll('[data-section]').length, 0)
  mode.selectedIndex = 3
  mode.onchange()
  click('Show assumed profile')
  await wait('HYPOTHETICAL')
  assert.ok(doc.querySelectorAll('[data-section]').length > 0)
  mode.selectedIndex = 0
  mode.onchange()
  assert.equal(doc.querySelectorAll('[data-section]').length, 0)
  for (const id of [0, 1]) {
    const station = doc.querySelector('[aria-label="Station"]')
    station.value = id
    station.onchange()
    doc
      .querySelectorAll('.oe-entry input')
      .forEach((input) => (input.value = '1.5'))
    click('Apply for session')
  }
  assert.equal(
    doc.querySelector('[data-spans]').getAttribute('data-spans'),
    '1',
  )
  click('Clear local LRUD')
  assert.equal(
    doc.querySelector('[data-spans]').getAttribute('data-spans'),
    '0',
  )
  click('Try LRUD demo')
  await wait('Fictional')
  assert.equal(doc.querySelectorAll('[data-section]').length, 44)
  assert.deepEqual(await fs.readFile(file), original)
})
const gltf = require('./gltf')
function readGLB(data) {
  assert.equal(data.toString('ascii', 0, 4), 'glTF')
  assert.equal(data.readUInt32LE(4), 2)
  assert.equal(data.readUInt32LE(8), data.length)
  const end = 20 + data.readUInt32LE(12)
  assert.equal(end % 4, 0)
  assert.equal(data.toString('ascii', 16, 20), 'JSON')
  const doc = JSON.parse(data.toString('utf8', 20, end))
  assert.equal(data.toString('ascii', end + 4, end + 7), 'BIN')
  const bin = data.subarray(end + 8)
  assert.equal(data.readUInt32LE(end), bin.length)
  assert.equal(doc.buffers[0].byteLength, bin.length)
  return { doc, bin }
}
test('glTF and GLB use identical buffers and preserve scale, axes, normals and gaps', () => {
  const part = tml.solve(demo3.rows(true)).parts[0]
  const files = gltf.generate(
    part,
    {},
    { format: 'both', line: true, samples: true, sidecar: true },
  )
  const { doc, bin } = readGLB(files['passage.glb'])
  const text = JSON.parse(files['passage.gltf'])
  const uri = text.buffers[0].uri
  delete text.buffers[0].uri
  assert.deepEqual(text, doc)
  assert.deepEqual(Buffer.from(uri.split(',')[1], 'base64'), bin)
  assert.equal(doc.nodes.length, 3)
  assert.equal(doc.accessors[2].count, 1056 * 3)
  assert.equal(doc.asset.extras.openLegs, 11)
  assert.equal(doc.accessors[0].count, 688)
  const manifest = JSON.parse(files['passage.scene.json'])
  assert.equal(manifest.spans.length, 33)
  assert.equal(manifest.stations[1].position.join(','), '6,-3,-5')
  assert.ok(!JSON.stringify(manifest).includes('latitude'))
  for (const mesh of doc.meshes) {
    const prim = mesh.primitives[0]
    const normal = doc.accessors[prim.attributes.NORMAL]
    const start = doc.bufferViews[normal.bufferView].byteOffset
    for (let i = 0; i < normal.count; i++) {
      const length = Math.hypot(
        ...[0, 4, 8].map((k) => bin.readFloatLE(start + 12 * i + k)),
      )
      assert.ok(Math.abs(length - 1) < 1e-6)
    }
    const idx = doc.accessors[prim.indices]
    const off = doc.bufferViews[idx.bufferView].byteOffset
    for (let i = 0; i < idx.count; i++)
      assert.ok(bin.readUInt32LE(off + 4 * i) < normal.count)
  }
})
test('assumptions require confirmation and cannot be exported as LRUD samples', () => {
  const part = tml.solve(demo3.rows()).parts[0]
  const options = { assumed: [2, 2, 1, 1] }
  assert.throws(() => gltf.generate(part, {}, {}))
  assert.throws(() => gltf.generate(part, {}, options))
  assert.throws(() =>
    gltf.generate(
      part,
      {},
      { ...options, samples: true, confirmAssumed: true },
    ),
  )
  const files = gltf.generate(part, {}, { ...options, confirmAssumed: true })
  assert.deepEqual(Object.keys(files), ['hypothetical-passage.glb'])
  assert.match(
    readGLB(files['hypothetical-passage.glb']).doc.nodes[0].name,
    /HYPOTHETICAL/,
  )
  const lines = gltf.generate(part, {}, { surface: false, line: true })
  assert.deepEqual(Object.keys(lines), ['survey-guides.glb'])
})
test('packaged 3D export prompts before writing outside the vault', async (t) => {
  const { plugin, doc, home, click, wait } = await ui(t, true)
  plugin.app.workspace.getActiveFile = () => null
  plugin.commands['survey-3d']()
  await wait('Try LRUD demo')
  click('Try LRUD demo')
  click('Export 3D')
  const button = doc.querySelector('.oe-export .mod-cta')
  assert.equal(button.disabled, true)
  const checks = doc.querySelectorAll('.oe-export input')
  checks[4].click()
  assert.equal(button.disabled, false)
  checks[3].click()
  assert.equal(button.disabled, true)
  checks[4].click()
  click('Export locally')
  await wait('Exported demo-passage.glb')
  const dest = path.join(
    home,
    (await fs.readdir(home)).find((s) => s.startsWith('KarstLink-')),
  )
  assert.deepEqual((await fs.readdir(dest)).sort(), [
    'demo-passage.glb',
    'demo-passage.scene.json',
  ])
  assert.equal(
    readGLB(await fs.readFile(path.join(dest, 'demo-passage.glb'))).doc.nodes
      .length,
    1,
  )
})
test('changed TML blocks export after review', async (t) => {
  const { plugin, doc, home, dir, click, wait } = await ui(t, true)
  const folder = path.join(dir, '..', '3 - Files')
  await fs.mkdir(folder)
  const file = path.join(folder, 'saved.tml')
  await fs.writeFile(file, demo3.archive())
  plugin.app.workspace.getActiveFile = () => null
  plugin.commands['survey-3d']()
  await wait('Choose a TML')
  const picker = doc.querySelector('[aria-label="TML survey"]')
  picker.selectedIndex = 1
  await picker.onchange()
  click('Export 3D')
  await fs.writeFile(file, demo3.archive(true))
  const checks = doc.querySelectorAll('.oe-export input')
  assert.equal(checks[0].disabled, true)
  assert.equal(checks[1].checked, true)
  checks[4].click()
  click('Export locally')
  await wait('survey changed')
  assert.deepEqual(await fs.readdir(home), ['vault'])
})
