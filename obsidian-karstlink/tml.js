const { inflateRawSync } = require('zlib')
const fs = require('fs/promises')
const path = require('path')
const limit = 4 * 1024 * 1024
const eligible = (p) =>
  typeof p === 'string' &&
  /\.tml$/i.test(p) &&
  !/(private|unpublished|protected|[:\\]|(?:^|\/)\.)/i.test(p) &&
  !p.split('/').includes('')
async function library(vault) {
  const paths = new Set(
    vault
      .getFiles()
      .map((f) => f.path)
      .filter(eligible),
  )
  // Obsidian may not index third-party attachment extensions.
  const dir = path.join(vault.adapter.getBasePath(), '3 - Files')
  try {
    if ((await fs.lstat(dir)).isDirectory())
      for (const f of await fs.readdir(dir, { withFileTypes: true })) {
        const p = '3 - Files/' + f.name
        if (f.isFile() && eligible(p)) paths.add(p)
      }
  } catch (e) {
    if (e.code !== 'ENOENT') throw e
  }
  return [...paths].sort()
}
async function read(vault, name) {
  if (!eligible(name)) throw Error('Choose a visible TML file.')
  let p = await fs.realpath(vault.adapter.getBasePath())
  const parts = name.split('/')
  for (const dir of parts.slice(0, -1)) {
    p = path.join(p, dir)
    if (!(await fs.lstat(p)).isDirectory())
      throw Error('Linked folders are excluded.')
  }
  const file = path.join(p, parts.at(-1))
  const st = await fs.lstat(file)
  if (!st.isFile() || st.size > limit)
    throw Error('Select a regular file under 4 MiB.')
  return fs.readFile(file)
}
function crc(data) {
  let v = -1
  for (const b of data) {
    v ^= b
    for (let i = 0; i < 8; i++) v = (v >>> 1) ^ (v & 1 ? 0xedb88320 : 0)
  }
  return (v ^ -1) >>> 0
}
// Single Data.xml ZIP member only. No extraction to disk.
function unpack(b) {
  const fail = () => {
    throw Error(
      'Unsupported or damaged TML archive. Expected one Data.xml entry.',
    )
  }
  const end = b.length - 22
  if (
    b.length < 106 ||
    b.length > limit ||
    b.readUInt32LE(end) !== 0x06054b50 ||
    b.readUInt32LE(end + 4) !== 0 ||
    b.readUInt16LE(end + 8) !== 1 ||
    b.readUInt16LE(end + 10) !== 1 ||
    b.readUInt16LE(end + 20)
  )
    fail()
  const c = b.readUInt32LE(end + 16)
  if (
    c + 54 > end ||
    b.readUInt32LE(c) !== 0x02014b50 ||
    b.readUInt32LE(c + 42) !== 0 ||
    b.readUInt32LE(0) !== 0x04034b50
  )
    fail()
  for (const [size, name] of [
    [26, 30],
    [c + 28, c + 46],
  ])
    if (
      b.readUInt16LE(size) !== 8 ||
      b.toString('utf8', name, name + 8) !== 'Data.xml'
    )
      fail()
  const start = 38 + b.readUInt16LE(28),
    size = b.readUInt32LE(c + 20),
    len = b.readUInt32LE(c + 24),
    method = b.readUInt16LE(c + 10)
  if (
    start + size > c ||
    len > limit ||
    !len ||
    ![0, 8].includes(method) ||
    b.readUInt16LE(8) !== method ||
    (b.readUInt16LE(6) | b.readUInt16LE(c + 8)) & 1
  )
    fail()
  const bytes = b.subarray(start, start + size)
  const decoded =
    method === 8 ? inflateRawSync(bytes, { maxOutputLength: limit }) : bytes
  if (decoded.length !== len || crc(decoded) !== b.readUInt32LE(c + 16)) fail()
  return new TextDecoder('utf-8', { fatal: true }).decode(decoded)
}
function parse(xml, Parser) {
  if (xml.length > limit || /<!DOCTYPE|<!ENTITY/i.test(xml))
    throw Error('Unsupported XML.')
  const doc = new Parser().parseFromString(xml, 'application/xml')
  const root = doc.documentElement
  if (root.tagName !== 'CaveFile' || doc.querySelector('parsererror'))
    throw Error('Invalid cave file.')
  const one = (n, k) => {
    const match = Array.from(n.children).filter((c) => c.tagName === k)
    if (match.length !== 1) throw Error('Missing or ambiguous ' + k)
    return match[0]
  }
  if (
    one(root, 'unit').textContent.trim() !== 'm' ||
    one(root, 'useMagneticAzimuth').textContent.trim() !== 'true'
  )
    throw Error('Only metre surveys with magnetic bearings are supported.')
  const records = Array.from(one(root, 'Data').children)
  if (records.length > 5000 || !records.length)
    throw Error('Expected 1–5000 survey rows.')
  return records.map((n) => {
    if (n.tagName !== 'SurveyData') throw Error('Unexpected row.')
    const fields = new Map()
    for (const e of n.children) {
      if (fields.has(e.tagName)) throw Error('Repeated survey field.')
      fields.set(e.tagName, e.textContent.trim())
    }
    const number = (k) => {
      const s = fields.get(k)
      if (
        !s ||
        !/^[-+]?\d+(?:\.\d*)?(?:e[-+]?\d+)?$/i.test(s) ||
        !Number.isFinite(+s)
      )
        throw Error('Invalid ' + k)
      return +s
    }
    const type = fields.get('Type'),
      excluded = fields.get('Excluded')
    const id = number('ID'),
      from = number('FromID'),
      target = number('ClosureToID')
    if (
      !['REAL', 'START', 'CLOSURE'].includes(type) ||
      !['false', 'true'].includes(excluded) ||
      ![id, from, target].every(Number.isSafeInteger) ||
      id < 0
    )
      throw Error('Unsupported survey row.')
    return {
      id,
      from,
      target,
      type,
      excluded: excluded === 'true',
      depth: number('Depth'),
      length: number('Length'),
      az: number('Azimut'),
      inclination: number('Inclination'),
      depthIn: number('DepthIn'),
      lrud: require('./lrud').measurements(fields),
      profile: fields.get('Profiletype') || 'unspecified',
    }
  })
}
function solve(rows) {
  const ids = new Map(),
    children = new Map(),
    parts = [],
    closures = [],
    placed = new Map()
  let excluded = 0,
    ambiguous = 0
  for (const r of rows) {
    if (ids.has(r.id)) throw Error('Duplicate station ID.')
    ids.set(r.id, r)
    if (r.excluded) {
      excluded++
      continue
    }
    if (r.type === 'CLOSURE') {
      closures.push(r)
      continue
    }
    if (r.type === 'START') {
      if (r.from !== -1) throw Error('Ambiguous start.')
      parts.push({
        start: r.id,
        stations: [{ ...r, x: 0, y: 0, z: 0 }],
        gaps: [],
      })
    } else {
      if (!children.has(r.from)) children.set(r.from, [])
      children.get(r.from).push(r)
    }
  }
  if (!parts.length) throw Error('No usable start.')
  for (const part of parts) {
    for (const a of part.stations) {
      placed.set(a.id, { part, a })
      for (const r of children.get(a.id) || []) {
        const dz = a.depth - r.depth
        if (
          r.length <= 0 ||
          r.length > 100000 ||
          Math.abs(dz) > r.length + 1e-7 ||
          r.az < 0 ||
          r.az > 360 ||
          r.inclination !== 0
        )
          continue
        const h = Math.sqrt(Math.max(0, r.length * r.length - dz * dz))
        const az = (r.az * Math.PI) / 180
        if (r.depthIn !== -1) ambiguous++
        part.stations.push({
          ...r,
          x: a.x + h * Math.sin(az),
          y: a.y + h * Math.cos(az),
          z: a.z + dz,
        })
      }
    }
  }
  let unresolved = 0
  for (const r of closures) {
    const p = placed.get(r.from),
      q = placed.get(r.target)
    if (!p || !q || p.part !== q.part || r.length !== 0) {
      unresolved++
      continue
    }
    const a = p.a,
      b = q.a
    p.part.gaps.push({
      from: a.id,
      to: b.id,
      error: Math.hypot(a.x - b.x, a.y - b.y, a.z - b.z),
    })
  }
  return {
    parts,
    excluded,
    ambiguous,
    unresolved,
    omitted: rows.length - excluded - closures.length - placed.size,
  }
}
// Candidate handoff in a separate local frame per start. Never write to a vault.
function scene(part) {
  return {
    schema: 'openexploration.centreline/1',
    units: 'm',
    axes: ['magnetic east', 'magnetic north', 'up'],
    origin: part.start,
    evidence: 'unadjusted centreline',
    stations: part.stations.map((s) => ({
      id: s.id,
      xyz: [s.x, s.y, s.z],
      depth: s.depth,
    })),
    legs: part.stations.slice(1).map((s) => [s.from, s.id]),
    closureResiduals: part.gaps.map((g) => ({ ...g })),
  }
}
module.exports = { eligible, library, read, crc, unpack, parse, solve, scene }
