const { createHash } = require('crypto')
const sides = 16
const directions = ['Left', 'Right', 'Up', 'Down']
const valid = (v) =>
  Array.isArray(v) &&
  v.length === 4 &&
  v.every((x) => Number.isFinite(x) && x > 0 && x <= 10000)
function measurements(fields) {
  return directions.map((name) => {
    const str = fields.get(name)
    const value = Number(str)
    return str &&
      /^[+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?$/i.test(str) &&
      value > 0 &&
      value <= 10000
      ? value
      : null
  })
}
// Keyed to exact source bytes, not a potentially reused station number or filename.
function localStore(app, bytes) {
  const key =
    'oe-karstlink:lrud:1:' + createHash('sha256').update(bytes).digest('hex')
  const persistent =
    typeof app.loadLocalStorage === 'function' &&
    typeof app.saveLocalStorage === 'function'
  let memory = {}
  function read() {
    const saved = persistent ? app.loadLocalStorage(key) : memory
    return Object.fromEntries(
      Object.entries(saved || {}).filter(
        ([i, v]) => /^\d+$/.test(i) && valid(v),
      ),
    )
  }
  const values = read()
  function write(id, entry) {
    if (entry !== null && !valid(entry))
      throw Error('Enter four positive distances in metres.')
    const latest = read()
    if (JSON.stringify(latest) !== JSON.stringify(values))
      throw Error('Local measurements changed. Reopen the survey.')
    if (entry === null) delete latest[id]
    else latest[id] = [...entry]
    if (persistent)
      app.saveLocalStorage(key, Object.keys(latest).length ? latest : null)
    else memory = latest
    if (entry === null) delete values[id]
    else values[id] = latest[id]
  }
  return {
    values,
    write,
    persistent,
    current: () => JSON.stringify(read()) === JSON.stringify(values),
  }
}
// Vertical ring seen looking along the incoming leg. Cardinal points are
// right, up, left and down. Intermediate vertices are modelled, never shots.
function ring(s, az, lrud) {
  const a = (az * Math.PI) / 180
  const [left, right, up, down] = lrud
  return Array.from({ length: sides }, (_, i) => {
    const t = (2 * Math.PI * i) / sides,
      c = Math.cos(t),
      v = Math.sin(t)
    const horizontal = c * (c > 0 ? right : left)
    return {
      x: s.x + horizontal * Math.cos(a),
      y: s.y - horizontal * Math.sin(a),
      z: s.z + v * (v > 0 ? up : down),
    }
  })
}
function reconstruct(part, values = {}, assumed = null) {
  if (assumed !== null && !valid(assumed))
    throw Error('Invalid preview dimensions.')
  const stations = new Map(part.stations.map((s) => [s.id, s]))
  const children = new Map()
  for (const s of part.stations.slice(1)) {
    if (!children.has(s.from)) children.set(s.from, [])
    children.get(s.from).push(s)
  }
  const sections = new Map(),
    spans = [],
    gaps = []
  const horizontal = (s) => {
    const a = stations.get(s.from)
    return a && Math.hypot(a.x - s.x, a.y - s.y) > 1e-6
  }
  for (const s of part.stations) {
    const next = children.get(s.id) || []
    const leg = s.type === 'START' ? (next.length === 1 ? next[0] : null) : s
    const manual = values[s.id]
    const dims = assumed || manual || s.lrud
    if (
      !valid(dims) ||
      !leg ||
      !horizontal(leg) ||
      (!manual && !assumed && s.profile !== 'VERTICAL')
    )
      continue
    sections.set(s.id, {
      id: s.id,
      az: leg.az,
      lrud: [...dims],
      source: assumed ? 'hypothetical' : manual ? 'user' : 'TML',
      vertices: ring(s, leg.az, dims),
    })
  }
  for (const s of part.stations.slice(1)) {
    const a = sections.get(s.from),
      b = sections.get(s.id),
      p = stations.get(s.from)
    let reason
    if (!a || !b) reason = 'Missing or unoriented section'
    else if (children.get(s.from).length !== 1) reason = 'Branch junction'
    else {
      // Do not join rings that turn back on each other or pass the next plane.
      const forward = (section, v) => {
        const angle = (section.az * Math.PI) / 180
        return (v.x - p.x) * Math.sin(angle) + (v.y - p.y) * Math.cos(angle)
      }
      if (
        Math.cos(((a.az - b.az) * Math.PI) / 180) <= 1e-6 ||
        a.vertices.some((v) => forward(b, v) >= forward(b, s) - 1e-6) ||
        b.vertices.some((v) => forward(a, v) <= 1e-6)
      )
        reason = 'Turn or overlapping sections'
    }
    if (reason) gaps.push({ from: s.from, to: s.id, reason })
    else spans.push({ from: s.from, to: s.id })
  }
  return { sections, spans, gaps, hypothetical: !!assumed }
}
function scene(part, values = {}, assumed = null) {
  const model = reconstruct(part, values, assumed)
  const vertices = [],
    triangles = [],
    offset = new Map()
  const sections = [...model.sections.values()].map(
    ({ vertices: points, ...s }) => {
      offset.set(s.id, vertices.length)
      vertices.push(...points.map((p) => [p.x, p.y, p.z]))
      return { ...s, firstVertex: offset.get(s.id) }
    },
  )
  for (const { from, to } of model.spans) {
    const a = offset.get(from),
      b = offset.get(to)
    for (let i = 0; i < sides; i++) {
      const j = (i + 1) % sides
      triangles.push([a + i, b + i, b + j], [a + i, b + j, a + j])
    }
  }
  return {
    schema: 'openexploration.passage/1',
    centreline: require('./tml').scene(part),
    sections,
    interpolation: {
      method: 'asymmetric vertical quarter ellipses, linear loft',
      verticesPerSection: sides,
      vertices,
      triangles,
      spans: model.spans,
    },
    gaps: model.gaps,
  }
}
module.exports = {
  valid,
  measurements,
  directions,
  localStore,
  reconstruct,
  scene,
  sides,
}
