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
async function ui(t) {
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
    vault: { adapter: new FileSystemAdapter(), getFolderByPath: () => true },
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
