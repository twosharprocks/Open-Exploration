// Coordinates at the geographic boundary are always [longitude, latitude].
const R = 6371008.8
const rad = Math.PI / 180
const limit = 4 * 1024 * 1024
const supported = /\.(?:kml|geojson|gpx)$/i
function num(x) {
  if (typeof x === 'number') return x
  return typeof x === 'string' &&
    /^[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i.test(x.trim())
    ? Number(x)
    : NaN
}
function position(lon, lat) {
  const x = num(lon),
    y = num(lat)
  return Math.abs(x) <= 180 && Math.abs(y) <= 90 ? [x, y] : null
}
// Spherical azimuthal equidistant view. Distance is exact on the sphere from origin only.
function project([a, b], [x, y]) {
  const d = (x - a) * rad,
    p = b * rad,
    q = y * rad
  const east = Math.sin(d) * Math.cos(q)
  const north =
    Math.cos(p) * Math.sin(q) - Math.sin(p) * Math.cos(q) * Math.cos(d)
  const cosine =
    Math.sin(p) * Math.sin(q) + Math.cos(p) * Math.cos(q) * Math.cos(d)
  const direction = Math.atan2(east, north)
  const distance = R * Math.atan2(Math.hypot(east, north), cosine)
  return {
    east: distance * Math.sin(direction),
    north: distance * Math.cos(direction),
    distance,
  }
}
function parseGeometry(name, text, Parser) {
  if (
    !supported.test(name) ||
    typeof text !== 'string' ||
    Buffer.byteLength(text) > limit
  )
    throw Error('Unsupported or oversized source.')
  const lines = [],
    points = []
  let count = 0,
    skipped = 0
  function point(v) {
    if (++count > 50000) throw Error('Too many vertices.')
    const p = Array.isArray(v) && position(v[0], v[1])
    if (!p) throw Error('Invalid geographic position.')
    return p
  }
  function line(vertices) {
    if (!Array.isArray(vertices) || vertices.length < 2)
      throw Error('Incomplete line.')
    lines.push(vertices.map(point))
  }
  if (/\.geojson$/i.test(name)) {
    function read(g, depth = 0) {
      if (!g) return
      if (
        depth > 12 ||
        (g.crs && g.crs.properties?.name !== 'urn:ogc:def:crs:OGC:1.3:CRS84')
      )
        throw Error('Expected WGS84 GeoJSON.')
      const child = (x) => read(x, depth + 1)
      switch (g.type) {
        case 'FeatureCollection':
          g.features.forEach(child)
          break
        case 'Feature':
          child(g.geometry)
          break
        case 'GeometryCollection':
          g.geometries.forEach(child)
          break
        case 'LineString':
          line(g.coordinates)
          break
        case 'MultiLineString':
          g.coordinates.forEach(line)
          break
        case 'Point':
          points.push(point(g.coordinates))
          break
        case 'MultiPoint':
          g.coordinates.forEach((x) => points.push(point(x)))
          break
      }
    }
    read(JSON.parse(text))
  } else {
    if (/<!DOCTYPE|<!ENTITY/i.test(text))
      throw Error('External definitions are unsupported.')
    const doc = new Parser().parseFromString(text, 'application/xml')
    const all = (el, name) => Array.from(el.getElementsByTagNameNS('*', name))
    if (all(doc, 'parsererror').length) throw Error('Invalid XML.')
    if (/\.gpx$/i.test(name)) {
      if (doc.documentElement.localName !== 'gpx') throw Error('Invalid GPX.')
      const pair = (n) => [n.getAttribute('lon'), n.getAttribute('lat')]
      for (const [type, pt] of [
        ['trkseg', 'trkpt'],
        ['rte', 'rtept'],
      ]) {
        for (const group of all(doc, type)) {
          const v = all(group, pt).map(pair)
          if (v.length === 1) points.push(point(v[0]))
          else if (v.length) line(v)
        }
      }
      for (const n of all(doc, 'wpt')) points.push(point(pair(n)))
    } else {
      if (doc.documentElement.localName !== 'kml') throw Error('Invalid KML.')
      for (const n of all(doc, 'coordinates')) {
        const kind = n.parentElement.localName
        if (!['LineString', 'Point'].includes(kind)) continue
        const coords = n.textContent
          .trim()
          .split(/\s+/)
          .map((x) => x.split(','))
        if (kind === 'LineString' && coords.length < 2) {
          skipped++
          continue
        }
        if (kind === 'LineString') line(coords)
        else points.push(point(coords[0]))
      }
      for (const track of all(doc, 'Track'))
        line(all(track, 'coord').map((n) => n.textContent.trim().split(/\s+/)))
    }
  }
  if (!count) throw Error('No supported points or lines.')
  return { lines, points, count, skipped }
}
// Candidate local scene boundary for a future viewer. No serializer or upload.
function scene(origin, geometry) {
  const convert = (v) => {
    const p = project(origin, v)
    return [p.east, p.north]
  }
  return {
    schema: 'openexploration.plan/1',
    frame: {
      projection: 'spherical-azimuthal-equidistant',
      radiusMetres: R,
      axes: ['east', 'north'],
      units: 'm',
      vertical: null,
    },
    evidence: 'source geometry, unverified',
    lines: geometry.lines.map((l) => l.map(convert)),
    points: geometry.points.map(convert),
  }
}
function sources(node) {
  return [
    ...new Set(
      node.edges
        .filter((e) => e.group === 'Surveys' && supported.test(e.to.path || ''))
        .map((e) => e.to),
    ),
  ]
}
module.exports = { position, project, parseGeometry, scene, sources, limit }
