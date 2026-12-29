const { parseDocument, isMap } = require('yaml')
const { isDeepStrictEqual: equal } = require('util')
const { parse, inspect, clean, https, cavity } = require('./core')

const kinds =
  'unclassified underground_cavity cave_system entrance cave_group karst_system sinkhole depression outcrop solution_tube spring lake mine landmark campsite region index'.split(
    ' ',
  )
const fields = {
  entity_type: 'Classification',
  'relationships.part_of': 'Parent',
  'relationships.components': 'Components',
  'relationships.entrances': 'Entrances',
  'relationships.potential_connections': 'Possible connections',
  'relationships.related_systems': 'Related systems',
  'provenance.contributor': 'Contributor credit',
  'permissions.licence': 'Licence URL',
  'permissions.location_disclosure': 'Location disclosure',
  'permissions.redistribution': 'Redistribution',
}
const choices = {
  entity_type: kinds,
  'permissions.location_disclosure': ['withhold', 'allow'],
  'permissions.redistribution': ['hold', 'allow'],
}
const multi = (key) =>
  key.startsWith('relationships.') && !key.endsWith('part_of')
const get = (data, key) =>
  key.split('.').reduce((v, k) => v?.[k], data) ?? (multi(key) ? [] : '')
const editable = (r) =>
  r &&
  r.id &&
  !r.hidden &&
  !r.invalid &&
  !r.issues.includes('Duplicate ID') &&
  !r.issues.includes('Set schema_version to 1')

function read(text, row) {
  const raw = Buffer.from(text)
  const check = inspect(raw, row.file)
  if (!editable(row) || !editable(check) || check.hash !== row.hash)
    throw Error('Record changed or protected. Rescan the folder.')
  const data = parse(raw)
  for (const key of Object.keys(fields)) {
    const v = get(data, key)
    if (
      multi(key)
        ? !Array.isArray(v) || v.some((x) => typeof x !== 'string')
        : typeof v !== 'string'
    )
      throw Error('Unexpected format for ' + fields[key] + '. No changes made.')
  }
  return data
}

// Patch only the requested YAML token spans. Re-parse to prove that unrelated
// properties survived. Never serialize an entire Obsidian document.
function plan(text, row, rows, draft) {
  const expected = read(text, row)
  const start = text.indexOf('\n') + 1
  const header = text.slice(start).split(/^---\r?$/m, 1)[0]
  const nl = text[start - 2] === '\r' ? '\r\n' : '\n'
  const doc = parseDocument(header)
  const changes = [],
    edits = []
  const targets = new Map(rows.filter(editable).map((r) => [r.id, r]))
  for (const [key, label] of Object.entries(fields)) {
    const old = get(expected, key)
    const value = draft[key] ?? old
    if (equal(value, old)) continue
    if (choices[key] && !choices[key].includes(value))
      throw Error('Choose a valid ' + label + '.')
    if (key === 'provenance.contributor' && value && !clean(value))
      throw Error('Use a public credit in plain text, up to 300 characters.')
    if (key === 'permissions.licence' && value && !https(value))
      throw Error(
        'Use a canonical HTTPS licence URL without a query or fragment.',
      )
    if (key.startsWith('relationships.')) {
      const ids = [value].flat().filter(Boolean)
      if (new Set(ids).size !== ids.length)
        throw Error('Duplicate relationship.')
      for (const id of ids) {
        if ([old].flat().includes(id)) continue
        const target = targets.get(id)
        if (!target || id === row.id)
          throw Error('Select another record from this folder.')
        if (key.endsWith('.entrances') && target.kind !== 'entrance')
          throw Error('Choose an entrance record.')
        if (
          key.endsWith('.related_systems') &&
          !['karst_system', 'cave_system'].includes(target.kind)
        )
          throw Error('Choose a system record.')
      }
    }
    const path = key.split('.')
    const name = path.at(-1)
    const parent = path.length === 1 ? doc.contents : doc.get(path[0], true)
    const obj = path.length === 1 ? expected : expected[path[0]]
    if (!isMap(parent) || parent.flow)
      throw Error('This record needs a standard ' + path[0] + ' section.')
    const node = parent.get(name, true)
    const next = value === '' ? null : value
    const encoded = JSON.stringify(next)
    if (node) {
      const [from, to] = node.range
      if (
        /[\r\n]/.test(header.slice(from, to)) ||
        node.items?.some((x) => x.comment || x.commentBefore)
      )
        throw Error(
          'Complex YAML in ' +
            label +
            ' is preserved. Edit this field separately.',
        )
      if (from === to) {
        const pos = header.slice(0, from).trimEnd().length
        edits.push([pos, pos, ' ' + encoded])
      } else edits.push([from, to, encoded])
    } else {
      const at = parent.items[0].key.range[0]
      const indent = header.slice(header.lastIndexOf('\n', at - 1) + 1, at)
      if (indent.trim()) throw Error('Unsupported indentation.')
      edits.push([at, at, name + ': ' + encoded + nl + indent])
    }
    obj[name] = next
    changes.push({ key, label, old, value })
  }
  if (!changes.length) throw Error('No fields have changed.')
  const parent = expected.relationships?.part_of
  if (
    expected.entity_type === 'entrance' &&
    parent &&
    changes.some((x) =>
      ['entity_type', 'relationships.part_of'].includes(x.key),
    ) &&
    (!cavity(targets.get(parent)?.kind) || parent === row.id)
  )
    throw Error('Select a cavity or cave system as the entrance parent.')
  const allow = expected.permissions?.redistribution === 'allow'
  if (
    allow &&
    (!https(expected.permissions.licence) ||
      !clean(expected.provenance?.contributor))
  )
    throw Error(
      'Add a licence and contributor credit, or set redistribution to hold.',
    )
  let updated = text
  for (const [a, b, s] of edits.sort((x, y) => y[0] - x[0]))
    updated = updated.slice(0, start + a) + s + updated.slice(start + b)
  if (!equal(parse(Buffer.from(updated)), expected))
    throw Error('Could not preserve other properties. Nothing written.')
  const reasons = inspect(Buffer.from(updated), row.file).issues
  return {
    updated,
    changes,
    reasons,
    confirm:
      allow ||
      changes.some(
        (x) =>
          x.key === 'permissions.location_disclosure' && x.value === 'allow',
      ),
  }
}
module.exports = { fields, choices, multi, get, editable, read, plan }
