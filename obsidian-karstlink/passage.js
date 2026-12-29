const { reconstruct, valid, directions, sides } = require('./lrud')
function paint(model, { project, tag, g, ribs, walls, selected }) {
  const points = new Map(
    [...model.sections].map(([id, s]) => [id, s.vertices.map(project)]),
  )
  const xy = (v) => v[0].toFixed(2) + ',' + v[1].toFixed(2)
  const accent = model.hypothetical ? '#ffc574' : '#8bf5eb'
  if (walls) {
    const faces = []
    for (const span of model.spans) {
      const a = points.get(span.from),
        b = points.get(span.to)
      for (let i = 0; i < sides; i++) {
        const j = (i + 1) % sides
        const vs = [a[i], b[i], b[j], a[j]]
        const z = (a[i][2] + a[j][2] + b[i][2] + b[j][2]) / 4
        const shade = Math.round(
          45 + 17 * Math.sin(((i + 0.5) * Math.PI * 2) / sides),
        )
        faces.push({ vs, z, shade })
      }
    }
    faces.sort((a, b) => a.z - b.z)
    const layer = tag(g, 'g', {
      'data-spans': model.spans.length,
      opacity: 0.74,
      'pointer-events': 'none',
    })
    // Batch long surveys by shade to bound SVG element count while orbiting.
    const buckets = new Map()
    for (const { vs, shade } of faces) {
      const d = 'M' + vs.map(xy).join('L') + 'Z'
      const color =
        'hsl(' + (model.hypothetical ? 34 : 185) + ',65%,' + shade + '%)'
      if (faces.length > 1600) {
        buckets.set(color, (buckets.get(color) || '') + d)
        continue
      }
      tag(layer, 'path', { d, fill: color, stroke: color, 'stroke-width': 0.6 })
    }
    for (const [color, d] of buckets)
      tag(layer, 'path', { d, fill: color, stroke: color, 'stroke-width': 0.5 })
  }
  if (ribs)
    for (const [id, ring] of points) {
      tag(g, 'polygon', {
        points: ring.map(xy).join(' '),
        fill: 'none',
        stroke: id === selected ? 'white' : accent,
        'stroke-width': id === selected ? 2 : 1,
        'stroke-dasharray': model.hypothetical ? '3 3' : 'none',
        'data-section': id,
        'pointer-events': 'none',
      })
      if (!model.hypothetical && (points.size < 100 || id === selected))
        for (let i = 0; i < sides; i += sides / 4) {
          const [cx, cy] = ring[i]
          tag(g, 'circle', {
            cx,
            cy,
            r: id === selected ? 3 : 2,
            fill: '#fff',
            'pointer-events': 'none',
          })
        }
    }
}
function sectionDiagram(parent, dims, preview) {
  const [left, right, up, down] = dims
  const scale = Math.min(132 / (left + right), 76 / (up + down))
  const x = 22 + left * scale + (132 - (left + right) * scale) / 2
  const y = 16 + up * scale + (76 - (up + down) * scale) / 2
  const NS = 'http://www.w3.org/2000/svg'
  function put(root, type, attrs, label) {
    const node = root.ownerDocument.createElementNS(NS, type)
    for (const [key, value] of Object.entries(attrs))
      node.setAttribute(key, value)
    if (label) node.textContent = label
    root.append(node)
    return node
  }
  const svg = put(parent, 'svg', {
    viewBox: '0 0 176 108',
    class: 'oe-profile',
    'aria-label': 'Vertical section looking along survey bearing',
  })
  const points = []
  for (let i = 0; i < sides; i++) {
    const c = Math.cos((2 * Math.PI * i) / sides),
      s = Math.sin((2 * Math.PI * i) / sides)
    points.push([
      x + c * scale * (c > 0 ? right : left),
      y - s * scale * (s > 0 ? up : down),
    ])
  }
  const color = preview ? '#ffb45c' : '#81e8db'
  put(svg, 'polygon', {
    points: points.map((a) => a.join(',')).join(' '),
    stroke: color,
    fill: color,
    'fill-opacity': 0.18,
  })
  for (const [i, name, dx, dy] of [
    [0, 'R', 10, 4],
    [4, 'U', 0, -5],
    [8, 'L', -10, 4],
    [12, 'D', 0, 13],
  ]) {
    const [u, v] = points[i]
    put(svg, 'line', {
      x1: x,
      y1: y,
      x2: u,
      y2: v,
      stroke: color,
      'stroke-dasharray': '3 2',
    })
    put(svg, 'circle', { cx: u, cy: v, r: 2, fill: preview ? color : 'white' })
    put(
      svg,
      'text',
      {
        x: u + dx,
        y: v + dy,
        'text-anchor': 'middle',
        fill: color,
        'font-size': 10,
      },
      name,
    )
  }
  put(svg, 'circle', { cx: x, cy: y, r: 2.5, fill: '#ff9d56' })
}
function inputs(parent, el, values, prefix) {
  const group = el(parent, 'div', '', 'oe-dims')
  const controls = directions.map((name, i) => {
    const label = el(group, 'label', name)
    const input = el(label, 'input')
    input.type = 'number'
    input.min = '0'
    input.step = 'any'
    input.placeholder = '—'
    input.setAttribute('aria-label', prefix + ' ' + name)
    input.value = values?.[i] ?? ''
    return input
  })
  return () => controls.map((input) => input.valueAsNumber)
}
function controls({ el, btn, parent, part, store, redraw }) {
  let assumed = null
  const container = el(parent, 'div', '', 'oe-passage')
  const bar = el(container, 'div', '', 'oe-bar')
  const mode = el(bar, 'select')
  mode.setAttribute('aria-label', 'Passage mode')
  for (const name of [
    'LRUD surfaces',
    'Sections only',
    'Centreline only',
    'Hypothetical preview',
  ])
    el(mode, 'option', name)
  const status = el(bar, 'span', '', 'oe-hint')
  const extra = el(container, 'div')
  const state = { model: null }
  function refresh() {
    state.assumed = assumed
    state.preview = mode.selectedIndex === 3
    state.model = reconstruct(part, store.values, assumed)
    const { sections, spans, gaps } = state.model
    status.textContent =
      (assumed ? 'ASSUMED · ' : '') +
      sections.size +
      ' sections · ' +
      spans.length +
      ' spans · ' +
      gaps.length +
      ' open legs'
    status.className = assumed ? 'oe-issues' : 'oe-hint'
    state.walls = mode.selectedIndex === 0 || !!assumed
    state.ribs = mode.selectedIndex !== 2
    state.bounds = state.ribs
      ? [...sections.values()].flatMap((s) => s.vertices)
      : []
  }
  function update() {
    refresh()
    redraw()
  }
  mode.onchange = () => {
    assumed = null
    extra.replaceChildren()
    if (mode.selectedIndex === 3) {
      el(
        extra,
        'div',
        'Hypothetical only · Uses one assumed profile throughout this start. No measurements are saved or replaced.',
        'oe-issues',
      )
      const get = inputs(extra, el, [2, 2, 1.5, 1.5], 'Assume')
      const message = el(extra, 'span', '', 'oe-issues')
      btn(extra, 'Show assumed profile', () => {
        const dims = get()
        if (!valid(dims)) {
          message.textContent = 'Enter four positive distances in metres.'
          return
        }
        assumed = dims
        message.textContent = ''
        update()
      })
    }
    update()
  }
  refresh()
  return {
    state,
    station(detail, s) {
      const entry = el(detail, 'div', '', 'oe-entry')
      const saved = store.values[s.id],
        raw = s.lrud
      const info = state.model.sections.get(s.id)
      el(entry, 'strong', 'LRUD · metres')
      el(
        entry,
        'div',
        saved
          ? 'Local measurement'
          : valid(raw)
            ? 'TML profile · ' + s.profile
            : 'Incomplete or missing LRUD',
        'oe-hint',
      )
      if (saved && raw?.some(Boolean))
        el(
          entry,
          'div',
          'Original · ' + raw.map((x) => x ?? '—').join(' / '),
          'oe-hint',
        )
      if (info) sectionDiagram(entry, info.lrud, !!assumed)
      if (mode.selectedIndex === 3 && !assumed) {
        el(entry, 'div', 'Choose preview dimensions above.', 'oe-hint')
      } else if (assumed) {
        el(
          entry,
          'div',
          'Assumed L/R/U/D · ' + assumed.join(' / '),
          'oe-issues',
        )
        el(
          entry,
          'div',
          'Return to LRUD surfaces to enter measurements.',
          'oe-hint',
        )
      } else {
        const get = inputs(entry, el, saved || raw, 'Station')
        const message = el(entry, 'div', '', 'oe-issues')
        const write = (values) => {
          try {
            store.write(s.id, values)
            update()
          } catch (e) {
            message.textContent = e.message
          }
        }
        btn(
          entry,
          store.persistent ? 'Save locally' : 'Apply for session',
          () => write(get()),
        )
        if (saved) btn(entry, 'Clear local LRUD', () => write(null))
        el(
          entry,
          'div',
          store.persistent
            ? 'Device only · tied to this file version.'
            : 'Session only · closing discards entries.',
          'oe-hint',
        )
      }
      if (info)
        el(
          entry,
          'div',
          'Facing ' + info.az.toFixed(1) + '° M · vertical section',
          'oe-hint',
        )
      const gap = state.model.gaps.find((g) => g.to === s.id)
      if (gap) el(entry, 'div', 'Open leg · ' + gap.reason, 'oe-hint')
    },
  }
}
module.exports = { controls, paint }
