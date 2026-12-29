const { parseDocument, isAlias, isScalar, visit } = require('yaml')
const { createHash, randomUUID } = require('crypto')
const fs = require('fs/promises')
const path = require('path')
const { homedir } = require('os')

const token = (x) =>
  typeof x === 'string' && /^[a-z0-9][a-z0-9_-]{0,95}$/i.test(x)
const clean = (x) =>
  typeof x === 'string' &&
  x.trim() &&
  x.length <= 300 &&
  !/[\p{C}\p{Zl}\p{Zp}<>\\]|\[\[|\]\]|:\/\//u.test(x)
function https(x) {
  if (typeof x !== 'string' || !/^https:\/\/[a-z0-9._~:/%-]+$/i.test(x))
    return false
  try {
    return x.startsWith('https://') && new URL(x).href === x
  } catch {
    return false
  }
}
function parse(raw) {
  const text = new TextDecoder('utf-8', { fatal: true })
    .decode(raw)
    .replace(/\r\n/g, '\n')
  const end = text.indexOf('\n---\n', 4)
  if (!text.startsWith('---\n') || end < 0 || end > 131076) throw Error()
  const doc = parseDocument(text.slice(4, end), {
    prettyErrors: false,
    uniqueKeys: true,
  })
  if (doc.errors.length || doc.warnings.length) throw Error()
  visit(doc, {
    Node(_, n) {
      if (isAlias(n) || n.anchor || n.tag) throw Error()
    },
    Pair(_, p) {
      if (
        !isScalar(p.key) ||
        typeof p.key.value !== 'string' ||
        ['<<', '__proto__', 'constructor', 'prototype'].includes(p.key.value)
      )
        throw Error()
    },
  })
  const data = doc.toJS({ maxAliasCount: 0 })
  if (!data || Array.isArray(data) || typeof data !== 'object') throw Error()
  return data
}
const cavity = (kind) => ['underground_cavity', 'cave_system'].includes(kind)
function inspect(raw, file, explore = false) {
  const d = parse(raw)
  const id = token(d.id) ? d.id : ''
  if (
    ('privacy' in d && d.privacy !== 'public') ||
    ('private' in d && d.private !== false) ||
    d.publish === false ||
    d.draft === true
  )
    return { id, hidden: true }
  const issues = []
  const kind = d.entity_type
  const title = clean(d.title) ? d.title : ''
  const licence = d.permissions?.licence
  const credit = d.provenance?.contributor
  const parent = kind === 'entrance' ? d.relationships?.part_of : null
  if (d.schema_version !== 1) issues.push('Set schema_version to 1')
  if (!id) issues.push('Missing or invalid id')
  if (!title) issues.push('Check title')
  if (!cavity(kind) && kind !== 'entrance')
    issues.push('Unsupported entity_type')
  if (kind === 'entrance' && !token(parent))
    issues.push('Use a parent ID in relationships.part_of')
  if (d.permissions?.redistribution !== 'allow')
    issues.push('Redistribution on hold')
  if (!https(licence)) issues.push('Missing or invalid HTTPS licence')
  if (!clean(credit)) issues.push('Check contributor credit')
  return {
    file,
    id,
    title,
    kind: typeof kind === 'string' ? kind : '',
    issues,
    ...(explore ? { links: require('./network').extract(d, raw) } : {}),
    credit: clean(credit) ? credit : '',
    licence: https(licence) ? licence : '',
    saved: createHash('sha256')
      .update(raw.toString('utf8').replace(/\r\n/g, '\n'))
      .digest('hex'),
    parent: token(parent) ? parent : null,
    hash: createHash('sha256').update(raw).digest('hex'),
  }
}
function reconcile(rows) {
  const ids = new Map()
  for (const r of rows) if (r.id) ids.set(r.id, ids.has(r.id) ? null : r)
  const visible = rows.filter((r) => !r.hidden)
  for (const r of visible)
    if (r.id && !ids.get(r.id)) r.issues.push('Duplicate ID')
  for (const r of visible)
    if (r.parent) {
      const p = ids.get(r.parent)
      if (!p || !cavity(p.kind) || p.issues.length)
        r.issues.push('Parent missing or blocked')
    }
  return visible
}
const safeFolder = (name) =>
  name &&
  !/[\\:]/.test(name) &&
  name
    .split('/')
    .every((part) => part && !/^\.|private|unpublished/i.test(part))
async function scan(root, folder, progress = () => {}, explore = false) {
  if (!safeFolder(folder))
    throw Error('Choose a public subfolder, not the vault root.')
  let dir = await fs.realpath(root)
  for (const part of folder.split('/')) {
    dir = path.join(dir, part)
    if (!(await fs.lstat(dir)).isDirectory())
      throw Error('Linked folders are excluded.')
  }
  const entries = (await fs.readdir(dir, { withFileTypes: true })).filter(
    (e) =>
      /\.md$/i.test(e.name) &&
      !/^\.|^template - |private|unpublished/i.test(e.name),
  )
  const rows = []
  for (let i = 0; i < entries.length; i += 12) {
    progress(i, entries.length)
    rows.push(
      ...(await Promise.all(
        entries.slice(i, i + 12).map(async (e) => {
          if (!e.isFile()) throw Error('Linked notes are excluded.')
          const file = folder + '/' + e.name
          const raw = await fs.readFile(path.join(dir, e.name))
          try {
            return inspect(raw, file, explore)
          } catch {
            return {
              file,
              id: '',
              title: '',
              kind: '',
              invalid: true,
              issues: ['Check YAML, duplicate keys or missing frontmatter'],
            }
          }
        }),
      )),
    )
  }
  return reconcile(rows).sort(
    (a, b) => a.issues.length - b.issues.length || a.file.localeCompare(b.file),
  )
}
function select(rows, picks) {
  if (!picks.size) throw Error('Approve at least one record.')
  const byFile = new Map(rows.map((r) => [r.file, r]))
  const chosen = new Map()
  for (const [file, hash] of picks) {
    const r = byFile.get(file)
    if (!r || !hash || r.hash !== hash || r.issues.length || chosen.has(r.id))
      throw Error('Selection changed or blocked. Rescan and review again.')
    chosen.set(r.id, r)
  }
  for (const r of chosen.values())
    if (r.parent && !cavity(chosen.get(r.parent)?.kind))
      throw Error('Also select the parent cavity ' + r.parent + '.')
  return [...chosen.values()]
}
function graph(records, base) {
  if (!https(base) || !base.endsWith('/'))
    throw Error('Enter a canonical HTTPS namespace ending in /.')
  const kl = 'https://ontology.uis-speleo.org/ontology/#'
  const dc = 'http://purl.org/dc/terms/'
  const type = 'http://www.w3.org/1999/02/22-rdf-syntax-ns#type'
  const lines = []
  const objects = records.map((r) => {
    const iri = base + r.id
    const node = { '@id': iri }
    function add(key, value, link = false) {
      node[key] = [link ? { '@id': value } : { '@value': value }]
      lines.push(
        '<' +
          iri +
          '> <' +
          key +
          '> ' +
          (link ? '<' + value + '>' : JSON.stringify(value)) +
          ' .',
      )
    }
    add('http://www.w3.org/2000/01/rdf-schema#label', r.title)
    add(dc + 'identifier', r.id)
    add(dc + 'license', r.licence, true)
    add(dc + 'creator', r.credit)
    if (r.kind === 'entrance') {
      add(type, 'http://www.w3.org/2003/01/geo/wgs84_pos#Point', true)
      add(kl + 'pointType', kl + 'entry', true)
      add(kl + 'relatedToUndergroundCavity', base + r.parent, true)
    } else add(type, kl + 'UndergroundCavity', true)
    return node
  })
  return {
    'catalog.ttl': lines.join('\n') + '\n',
    'catalog.jsonld': JSON.stringify(objects, null, 2) + '\n',
  }
}
async function save(root, files, home = homedir()) {
  return saveFiles(root, files, home, ['catalog.ttl', 'catalog.jsonld'])
}
async function saveFiles(root, files, home, names) {
  if (
    !names.length ||
    names.some((n) => !/^[a-z0-9.-]+$/.test(n) || n.startsWith('.'))
  )
    throw Error('Invalid filename')
  const parent = await fs.realpath(home)
  const dest = path.join(
    parent,
    'KarstLink-' + new Date().toISOString().slice(0, 10) + '-' + randomUUID(),
  )
  const rel = path.relative(await fs.realpath(root), dest)
  if (!path.isAbsolute(rel) && !rel.startsWith('..' + path.sep))
    throw Error('Output must be outside this vault.')
  await fs.mkdir(dest, { mode: 0o700 })
  for (const name of names)
    await fs.writeFile(path.join(dest, name), files[name], {
      flag: 'wx',
      mode: 0o600,
    })
  return dest
}
module.exports = {
  parse,
  clean,
  cavity,
  scan,
  select,
  graph,
  save,
  saveFiles,
  inspect,
  reconcile,
  safeFolder,
  https,
}
