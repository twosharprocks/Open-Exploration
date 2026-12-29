// Standalone glTF 2.0 and GLB. Local survey ENU -> right-handed, Y-up metres.
const { scene } = require('./lrud')
const { createHash } = require('crypto')
const axes = ([east, north, up]) => [east, up, -north].map(Math.fround)
const sub = (a, b) => a.map((v, i) => v - b[i])
const cross = ([x, y, z], [a, b, c]) => [
  y * c - z * b,
  z * a - x * c,
  x * b - y * a,
]
function unit(v) {
  const d = Math.hypot(...v)
  if (!Number.isFinite(d) || d < 1e-12)
    throw Error(
      'Degenerate geometry at export precision. Check station spacing and dimensions.',
    )
  return v.map((x) => x / d)
}
function mesh(name, role, color) {
  return { name, role, color, vertices: [], indices: [] }
}
function walls(model, hypothetical) {
  const m = mesh(
    hypothetical ? 'HYPOTHETICAL passage' : 'Interpolated passage',
    hypothetical ? 'assumed-profile' : 'interpolated-lrud',
    hypothetical ? [0.93, 0.4, 0.08] : [0.055, 0.56, 0.55],
  )
  const remap = new Map()
  for (const face of model.interpolation.triangles) {
    for (const idx of face) {
      if (!remap.has(idx))
        remap.set(
          idx,
          m.vertices.push(axes(model.interpolation.vertices[idx])) - 1,
        )
      m.indices.push(remap.get(idx))
    }
  }
  return m
}
// Triangulated guides survive importers that ignore glTF LINES and POINTS.
// They are separate objects and are never part of the passage surface.
function centreline(model) {
  const m = mesh('Survey centreline', 'survey-guide', [1, 0.33, 0.08])
  const xyz = new Map(model.centreline.stations.map((s) => [s.id, s.xyz]))
  for (const [from, to] of model.centreline.legs) {
    const a = xyz.get(from),
      b = xyz.get(to),
      dir = unit(sub(b, a))
    const u = unit(cross(dir, Math.abs(dir[2]) < 0.9 ? [0, 0, 1] : [1, 0, 0])),
      v = cross(dir, u)
    const start = m.vertices.length
    for (const p of [a, b])
      for (let i = 0; i < 8; i++) {
        const angle = (i * Math.PI) / 4
        m.vertices.push(
          axes(
            p.map(
              (x, k) =>
                x + 0.035 * (Math.cos(angle) * u[k] + Math.sin(angle) * v[k]),
            ),
          ),
        )
      }
    for (let i = 0; i < 8; i++) {
      const j = (i + 1) % 8
      m.indices.push(
        start + i,
        start + j,
        start + i + 8,
        start + j,
        start + j + 8,
        start + i + 8,
      )
    }
  }
  return m
}
function markers(model) {
  const m = mesh('LRUD samples', 'input-markers', [0.88, 0.94, 1])
  for (const section of model.sections) {
    for (const offset of [0, 4, 8, 12]) {
      const p = model.interpolation.vertices[section.firstVertex + offset],
        n = m.vertices.length
      for (const [x, y, z] of [
        [1, 0, 0],
        [0, 1, 0],
        [-1, 0, 0],
        [0, -1, 0],
        [0, 0, 1],
        [0, 0, -1],
      ])
        m.vertices.push(
          axes([p[0] + 0.06 * x, p[1] + 0.06 * y, p[2] + 0.06 * z]),
        )
      for (let i = 0; i < 4; i++) {
        const j = (i + 1) % 4
        m.indices.push(n + i, n + j, n + 4, n + j, n + i, n + 5)
      }
    }
  }
  return m
}
function normals({ vertices, indices }) {
  const sums = vertices.map(() => [0, 0, 0])
  for (let i = 0; i < indices.length; i += 3) {
    const a = indices[i],
      b = indices[i + 1],
      c = indices[i + 2]
    const normal = unit(
      cross(sub(vertices[b], vertices[a]), sub(vertices[c], vertices[a])),
    )
    for (const k of [a, b, c])
      for (let j = 0; j < 3; j++) sums[k][j] += normal[j]
  }
  return sums.map(unit)
}
function binary(doc, buffer) {
  const raw = Buffer.from(JSON.stringify(doc))
  const size = (raw.length + 3) & ~3
  const header = Buffer.alloc(20),
    bin = Buffer.alloc(8)
  header.write('glTF')
  header.writeUInt32LE(2, 4)
  header.writeUInt32LE(size + 28 + buffer.length, 8)
  header.writeUInt32LE(size, 12)
  header.write('JSON', 16)
  bin.writeUInt32LE(buffer.length)
  bin.write('BIN\0', 4)
  return Buffer.concat([
    header,
    raw,
    Buffer.alloc(size - raw.length, 32),
    bin,
    buffer,
  ])
}
function encode(layers, extras) {
  const doc = {
    asset: { version: '2.0', generator: 'OpenExploration KarstLink', extras },
    scene: 0,
    scenes: [{ name: extras.evidence, nodes: layers.map((_, i) => i) }],
    nodes: [],
    meshes: [],
    materials: [],
    bufferViews: [],
    accessors: [],
    buffers: [],
  }
  const chunks = []
  let length = 0
  function accessor(values, kind) {
    const index = kind === 'indices'
    const count = values.length
    const bytes = Buffer.alloc(count * (index ? 4 : 12))
    const acc = {
      bufferView: chunks.length,
      componentType: index ? 5125 : 5126,
      count,
      type: index ? 'SCALAR' : 'VEC3',
    }
    if (index) values.forEach((n, i) => bytes.writeUInt32LE(n, i * 4))
    else {
      const min = [Infinity, Infinity, Infinity],
        max = [-Infinity, -Infinity, -Infinity]
      values.forEach((v, i) =>
        v.forEach((n, k) => {
          const x = Math.fround(n)
          if (!Number.isFinite(x)) throw Error('Non-finite coordinate.')
          bytes.writeFloatLE(x, 12 * i + 4 * k)
          min[k] = Math.min(min[k], x)
          max[k] = Math.max(max[k], x)
        }),
      )
      if (kind === 'position') Object.assign(acc, { min, max })
    }
    doc.bufferViews.push({
      buffer: 0,
      byteOffset: length,
      byteLength: bytes.length,
      target: index ? 34963 : 34962,
    })
    length += bytes.length
    chunks.push(bytes)
    return doc.accessors.push(acc) - 1
  }
  for (const m of layers) {
    const i = doc.meshes.length
    const attributes = {
      POSITION: accessor(m.vertices, 'position'),
      NORMAL: accessor(normals(m), 'normal'),
    }
    const indices = accessor(m.indices, 'indices')
    doc.materials.push({
      name: m.name,
      doubleSided: true,
      pbrMetallicRoughness: {
        baseColorFactor: [...m.color, 1],
        metallicFactor: 0,
        roughnessFactor: 0.83,
      },
    })
    doc.meshes.push({
      name: m.name,
      primitives: [{ attributes, indices, material: i, mode: 4 }],
    })
    doc.nodes.push({ name: m.name, mesh: i, extras: { role: m.role } })
  }
  doc.buffers.push({ byteLength: length })
  return { doc, buffer: Buffer.concat(chunks) }
}
function generate(part, values, options) {
  const {
    assumed = null,
    demo = false,
    format = 'glb',
    surface = true,
    line = false,
    samples = false,
    sidecar = false,
  } = options
  if (!['glb', 'gltf', 'both'].includes(format))
    throw Error('Choose an export format.')
  if (assumed && (!surface || samples || !options.confirmAssumed))
    throw Error(
      'Assumed walls need explicit approval and cannot include LRUD samples.',
    )
  const model = scene(part, values, assumed)
  const layers = []
  if (surface) layers.push(walls(model, !!assumed))
  if (line) layers.push(centreline(model))
  if (samples) layers.push(markers(model))
  if (!layers.length || layers.some((m) => !m.indices.length))
    throw Error('No geometry for the selected layers.')
  const evidence = [
    demo ? 'SYNTHETIC' : 'Local',
    assumed ? 'HYPOTHETICAL' : surface ? 'Interpolated LRUD' : 'Survey guides',
  ].join(' ')
  const extras = {
    schema: 'openexploration.gltf/1',
    evidence,
    units: 'metres',
    axes: ['magnetic east', 'up', 'magnetic south'],
    origin: 'selected start',
    navigation: false,
  }
  if (surface)
    Object.assign(extras, {
      openLegs: model.gaps.length,
      spanCount: model.interpolation.spans.length,
      method: model.interpolation.method,
    })
  if (assumed) extras.assumedLRUD = assumed
  const { doc, buffer } = encode(layers, extras)
  const prefix =
    (demo ? 'demo-' : '') +
    (assumed ? 'hypothetical-passage' : surface ? 'passage' : 'survey-guides')
  const files = {}
  if (format !== 'gltf') files[prefix + '.glb'] = binary(doc, buffer)
  if (format !== 'glb') {
    doc.buffers[0].uri =
      'data:application/octet-stream;base64,' + buffer.toString('base64')
    files[prefix + '.gltf'] = Buffer.from(JSON.stringify(doc, null, 2))
  }
  if (sidecar) {
    const manifest = {
      ...extras,
      files: Object.entries(files).map(([name, data]) => ({
        name,
        sha256: createHash('sha256').update(data).digest('hex'),
      })),
      layers: layers.map((m) => ({
        name: m.name,
        role: m.role,
        triangles: m.indices.length / 3,
      })),
      stations: model.centreline.stations.map(({ id, xyz }) => ({
        id,
        position: axes(xyz),
      })),
      legs: model.centreline.legs,
      closureResiduals: model.centreline.closureResiduals,
    }
    if (surface || samples)
      manifest.sections = model.sections.map(({ id, lrud, source, az }) => ({
        id,
        lrud,
        source,
        magneticAzimuth: az,
      }))
    if (surface) {
      manifest.spans = model.interpolation.spans.map((s, i) => ({
        ...s,
        firstTriangle: 2 * model.interpolation.verticesPerSection * i,
        triangleCount: 2 * model.interpolation.verticesPerSection,
      }))
      manifest.gaps = model.gaps
    }
    files[prefix + '.scene.json'] = Buffer.from(
      JSON.stringify(manifest, null, 2),
    )
  }
  return files
}
module.exports = { axes, generate }
