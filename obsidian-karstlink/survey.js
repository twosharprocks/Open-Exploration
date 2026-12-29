const { Modal, FileSystemAdapter } = require('obsidian')
const t = require('./tml')
const deg = Math.PI / 180
function rotate(p, yaw, pitch) {
  const a = yaw * deg,
    b = pitch * deg
  const right = p.x * Math.cos(a) - p.y * Math.sin(a)
  const forward = p.x * Math.sin(a) + p.y * Math.cos(a)
  return [
    right,
    -forward * Math.sin(b) - p.z * Math.cos(b),
    p.z * Math.sin(b) - forward * Math.cos(b),
  ]
}
function tag(parent, type, props, text) {
  const e = parent.ownerDocument.createElementNS(
    'http://www.w3.org/2000/svg',
    type,
  )
  for (const [k, v] of Object.entries(props)) e.setAttribute(k, v)
  if (text !== undefined) e.textContent = text
  parent.append(e)
  return e
}
function colour(s, low, high) {
  const f = (s.depth - low) / Math.max(0.01, high - low)
  return 'hsl(' + (165 + 103 * f) + ',91%,' + (62 + 11 * f) + '%)'
}
const metres = (x) => x.toFixed(2) + ' m'
function viewer(c, data, el, btn, store, app, source) {
  const toolbar = el(c, 'div', '', 'oe-bar')
  const parts = el(toolbar, 'select')
  parts.setAttribute('aria-label', 'Survey start')
  for (const { start, stations } of data.parts)
    el(
      parts,
      'option',
      'Start ' + start + ' · ' + (stations.length - 1) + ' legs',
    )
  const panel = el(c, 'div')
  function display() {
    panel.replaceChildren()
    const part = data.parts[parts.selectedIndex]
    const stations = part.stations,
      byID = new Map(stations.map((s) => [s.id, s]))
    const min = (k) => Math.min(...stations.map((s) => s[k]))
    const max = (k) => Math.max(...stations.map((s) => s[k]))
    const low = min('depth'),
      high = max('depth')
    const mid = (k) => (max(k) + min(k)) / 2
    const origin = { x: mid('x'), y: mid('y'), z: mid('z') }
    const baseExtent = Math.max(
      0.5,
      ...stations.map((s) =>
        Math.hypot(s.x - origin.x, s.y - origin.y, s.z - origin.z),
      ),
    )
    let yaw = -32,
      pitch = 36,
      zoom = 1,
      pan = [0, 0],
      selected = stations[0],
      drag = null
    const summary = el(panel, 'div', '', 'oe-vitals')
    for (const [label, value] of [
      [
        'Total leg length',
        metres(stations.slice(1).reduce((sum, r) => sum + r.length, 0)),
      ],
      ['Depth range', low.toFixed(1) + ' – ' + high.toFixed(1) + ' m'],
      ['Closure checks', part.gaps.length],
    ]) {
      const col = el(summary, 'div')
      el(col, 'small', label)
      el(col, 'strong', String(value))
    }
    const controls = el(panel, 'div', '', 'oe-bar')
    const setView = (a, b) => {
      yaw = a
      pitch = b
      zoom = 1
      pan = [0, 0]
      draw()
    }
    btn(controls, '3D', () => setView(-32, 36))
    btn(controls, 'Plan', () => setView(0, 90))
    btn(controls, 'Profile', () => setView(0, 0))
    btn(controls, 'Fit', () => setView(yaw, pitch))
    btn(controls, '−', () => magnify(0.75))
    btn(controls, '+', () => magnify(1.333))
    function toggle(title, on) {
      const label = el(controls, 'label')
      const box = el(label, 'input')
      box.type = 'checkbox'
      box.checked = on
      box.onchange = () => draw()
      label.append(' ' + title)
      return box
    }
    const skeleton = toggle('Centreline', true)
    const labels = toggle('Station IDs', stations.length <= 25)
    const closures = toggle('Closure gaps', true)
    const passage = require('./passage')
    let extent = baseExtent
    let exportBox
    const layers = passage.controls({
      el,
      btn,
      parent: panel,
      part,
      store,
      redraw: () => {
        exportBox?.replaceChildren()
        fitBounds()
        pan = [0, 0]
        choose(selected)
      },
    })
    function fitBounds() {
      extent = baseExtent
      for (const v of layers.state.bounds)
        extent = Math.max(
          extent,
          Math.hypot(v.x - origin.x, v.y - origin.y, v.z - origin.z),
        )
    }
    fitBounds()
    exportBox = el(panel, 'div')
    panel.addEventListener('input', (event) => {
      if (event.target.matches('.oe-dims input')) exportBox.replaceChildren()
    })
    btn(
      controls,
      'Export 3D',
      () => {
        require('./export3d').review({
          app,
          part,
          store,
          state: layers.state,
          el,
          btn,
          container: exportBox,
          source,
        })
      },
      'mod-cta',
    )
    const grid = el(panel, 'div', '', 'oe-3grid')
    const box = el(grid, 'div')
    const svg = tag(box, 'svg', {
      viewBox: '0 0 580 420',
      class: 'oe-3scene',
      tabindex: 0,
      'aria-label':
        'Survey centreline. Arrow keys orbit, plus and minus zoom. Shift drag pans.',
    })
    el(
      box,
      'div',
      'Drag to orbit · Shift-drag to pan · Scroll to zoom · Select a station or leg',
      'oe-hint',
    )
    const side = el(grid, 'div', '', 'oe-station')
    el(side, 'strong', 'Station inspector')
    const picker = el(side, 'select')
    picker.setAttribute('aria-label', 'Station')
    for (const s of [...stations].sort((a, b) => a.id - b.id))
      el(picker, 'option', 'Station ' + s.id).value = s.id
    picker.onchange = () => choose(byID.get(+picker.value))
    const detail = el(side, 'div')
    function choose(s) {
      selected = s
      picker.value = s.id
      detail.replaceChildren()
      layers.station(detail, s)
      const items = [
        ['Depth', metres(s.depth)],
        ['East', metres(s.x)],
        ['North', metres(s.y)],
        ['Up from start', metres(s.z)],
      ]
      if (s.type === 'REAL')
        items.push(
          ['From', s.from],
          ['Length', metres(s.length)],
          ['Bearing', s.az.toFixed(2) + '° M'],
        )
      for (const [label, value] of items) {
        const line = el(detail, 'div', '', 'oe-measure')
        el(line, 'span', label)
        el(line, 'strong', String(value))
      }
      if (s.type === 'REAL' && s.depthIn !== -1)
        el(
          detail,
          'p',
          'DepthIn present. Derived from station depths.',
          'oe-issues',
        )
      const adjacent = el(detail, 'div', '', 'oe-bar')
      if (s.type === 'REAL')
        btn(adjacent, '← ' + s.from, () => choose(byID.get(s.from)))
      for (const next of stations.filter((n) => n.from === s.id))
        btn(adjacent, next.id + ' →', () => choose(next))
      btn(detail, 'Centre station', () => {
        const [x, y] = local(s)
        pan = [-x * scale(), -y * scale()]
        draw()
      })
      for (const gap of part.gaps.filter(
        (g) => g.from === s.id || g.to === s.id,
      ))
        el(
          detail,
          'p',
          'Closure ' +
            gap.from +
            ' → ' +
            gap.to +
            ' · ' +
            metres(gap.error) +
            ' residual',
          'oe-issues',
        )
      draw()
    }
    if (part.gaps.length) {
      const gap = el(side, 'select')
      gap.setAttribute('aria-label', 'Inspect closure gap')
      el(gap, 'option', 'Inspect closure gap')
      for (const g of part.gaps)
        el(gap, 'option', g.from + ' → ' + g.to + ' · ' + metres(g.error))
      gap.onchange = () => {
        const g = part.gaps[gap.selectedIndex - 1]
        if (g) choose(byID.get(g.from))
      }
    }
    const local = (s) =>
      rotate(
        { x: s.x - origin.x, y: s.y - origin.y, z: s.z - origin.z },
        yaw,
        pitch,
      )
    const scale = () => (176 / extent) * zoom
    function magnify(f, x = 290, y = 210) {
      const old = zoom
      zoom = Math.max(0.2, Math.min(100, zoom * f))
      pan = [
        x - 290 - ((x - 290 - pan[0]) * zoom) / old,
        y - 210 - ((y - 210 - pan[1]) * zoom) / old,
      ]
      draw()
    }
    function draw() {
      const k = scale()
      const coords = new Map(
        stations.map((s) => {
          const [x, y, z] = local(s)
          return [s.id, [290 + pan[0] + x * k, 210 + pan[1] + y * k, z]]
        }),
      )
      const g = svg.ownerDocument.createElementNS(svg.namespaceURI, 'g')
      function line(a, b, stroke, width, extra = {}) {
        return tag(g, 'line', {
          x1: a[0],
          y1: a[1],
          x2: b[0],
          y2: b[1],
          stroke,
          'stroke-width': width,
          'stroke-linecap': 'round',
          ...extra,
        })
      }
      const base = min('z') - origin.z
      function floor(x, y) {
        const p = rotate({ x, y, z: base }, yaw, pitch)
        return [290 + pan[0] + k * p[0], 210 + pan[1] + k * p[1]]
      }
      if (pitch > 4)
        for (let i = -5; i <= 5; i++) {
          const v = (extent * i) / 5
          line(floor(v, -extent), floor(v, extent), '#24424b', 0.8)
          line(floor(-extent, v), floor(extent, v), '#24424b', 0.8)
        }
      passage.paint(layers.state.model, {
        tag,
        g,
        selected: selected.id,
        ribs: layers.state.ribs,
        walls: layers.state.walls,
        project: (v) => {
          const [x, y, z] = local(v)
          return [290 + pan[0] + x * k, 210 + pan[1] + y * k, z]
        },
      })
      if (layers.state.model.hypothetical)
        tag(
          g,
          'text',
          { x: 12, y: 17, fill: '#ffbd67' },
          'HYPOTHETICAL · ASSUMED LRUD',
        )
      if (closures.checked)
        for (const gap of part.gaps)
          line(coords.get(gap.from), coords.get(gap.to), '#ffae57', 2, {
            'stroke-dasharray': '4 5',
            'data-gap': gap.from,
          })
      const showLegs =
        skeleton.checked ||
        !layers.state.ribs ||
        !layers.state.model.sections.size
      const sorted = stations
        .slice(1)
        .sort((a, b) => coords.get(a.id)[2] - coords.get(b.id)[2])
      for (const s of sorted) {
        const a = coords.get(s.from),
          b = coords.get(s.id)
        const hot = selected === s || s.from === selected.id
        if (showLegs) line(a, b, '#0b1d27', hot ? 7 : 4)
        if (showLegs)
          line(a, b, colour(s, low, high), hot ? 4 : 2.5, { 'data-leg': s.id })
        line(a, b, 'transparent', 10, { 'data-id': s.id })
      }
      const shown = []
      for (const s of [selected, ...stations.filter((r) => r !== selected)]) {
        const [x, y] = coords.get(s.id)
        if (x < -10 || y < -10 || x > 590 || y > 430) continue
        if (!showLegs && s !== selected) continue
        const marker = tag(g, 'circle', {
          cx: x,
          cy: y,
          r: s.type === 'START' ? 5 : stations.length < 120 ? 3.8 : 2.2,
          fill: s.type === 'START' ? '#ff9d56' : colour(s, low, high),
          stroke: '#10242b',
          'data-id': s.id,
        })
        tag(marker, 'title', {}, 'Station ' + s.id + ' · ' + metres(s.depth))
        if (
          (s === selected || labels.checked) &&
          shown.length < 85 &&
          !shown.some(([a, b]) => Math.abs(x - a) < 29 && Math.abs(y - b) < 15)
        ) {
          tag(g, 'text', { x: x + 7, y: y - 6 }, String(s.id))
          shown.push([x, y])
        }
      }
      const [sx, sy] = coords.get(selected.id)
      tag(g, 'circle', {
        cx: sx,
        cy: sy,
        r: 8,
        stroke: 'white',
        'stroke-width': 2,
        fill: 'none',
        'pointer-events': 'none',
      })
      for (const [label, x, y, z, color] of [
        ['E', 1, 0, 0, '#ffaf69'],
        ['N', 0, 1, 0, '#5feed2'],
        ['Up', 0, 0, 1, '#98bdff'],
      ]) {
        const [u, v] = rotate({ x, y, z }, yaw, pitch)
        if (Math.hypot(u, v) < 0.1) continue
        line([50, 52], [50 + u * 27, 52 + v * 27], color, 2)
        tag(
          g,
          'text',
          {
            x: 50 + u * 37,
            y: 56 + v * 37,
            'text-anchor': 'middle',
            fill: color,
          },
          label,
        )
      }
      const bar = 10 ** Math.floor(Math.log10(120 / k))
      const width = bar * ([5, 2, 1].find((f) => f * bar * k <= 120) || 1)
      line([18, 400], [18 + width * k, 400], '#d8f5fa', 2)
      tag(g, 'text', { x: 18, y: 391 }, Number(width.toPrecision(3)) + ' m')
      tag(
        g,
        'text',
        { x: 562, y: 24, 'text-anchor': 'end' },
        Math.round(pitch) + '° elevation · ' + zoom.toFixed(1) + '×',
      )
      tag(
        g,
        'text',
        { x: 562, y: 399, 'text-anchor': 'end' },
        'Magnetic north · 1:1 vertical',
      )
      svg.replaceChildren(g)
    }
    function orbit(a, b) {
      yaw += a
      pitch = Math.min(90, Math.max(-90, pitch + b))
    }
    function xy(e) {
      const r = svg.getBoundingClientRect()
      return [
        ((e.clientX - r.left) * 580) / r.width,
        ((e.clientY - r.top) * 420) / r.height,
      ]
    }
    svg.onpointerdown = (e) => {
      const [x, y] = xy(e)
      drag = {
        x,
        y,
        id: e.target.getAttribute('data-id'),
        pan: e.shiftKey,
        moved: false,
      }
      svg.setPointerCapture(e.pointerId)
    }
    let frame
    svg.onpointermove = (e) => {
      if (!drag) return
      const [x, y] = xy(e),
        dx = x - drag.x,
        dy = y - drag.y
      if (!drag.moved && Math.hypot(dx, dy) < 3) return
      if (drag.pan) {
        pan[0] += dx
        pan[1] += dy
      } else orbit(-dx * 0.45, dy * 0.4)
      Object.assign(drag, { x, y, moved: true })
      if (!frame)
        frame = svg.ownerDocument.defaultView.requestAnimationFrame(() => {
          frame = null
          if (svg.isConnected) draw()
        })
    }
    svg.onpointerup = () => {
      if (drag && !drag.moved && drag.id !== null) choose(byID.get(+drag.id))
      drag = null
    }
    svg.onpointercancel = () => {
      drag = null
    }
    svg.onwheel = (e) => {
      e.preventDefault()
      magnify(e.deltaY > 0 ? 0.85 : 1 / 0.85, ...xy(e))
    }
    svg.onkeydown = (e) => {
      const a = { ArrowLeft: 10, ArrowRight: -10 }[e.key],
        b = { ArrowDown: -10, ArrowUp: 10 }[e.key]
      if (a || b) {
        orbit(a || 0, b || 0)
        draw()
      } else if (['+', '=', '-'].includes(e.key))
        magnify(e.key === '-' ? 0.8 : 1.25)
      else return
      e.preventDefault()
    }
    choose(selected)
  }
  parts.onchange = display
  display()
  const notes = []
  if (data.parts.length > 1) notes.push('Starts shown separately')
  if (data.excluded) notes.push(data.excluded + ' excluded rows')
  if (data.omitted) notes.push(data.omitted + ' unplaced legs')
  if (data.unresolved) notes.push(data.unresolved + ' unresolved closures')
  if (data.ambiguous) notes.push(data.ambiguous + ' DepthIn values ignored')
  if (notes.length) el(c, 'div', notes.join(' · '), 'oe-issues')
  el(
    c,
    'div',
    'Shallow green → deep violet · Orange start · Dashed gaps are unadjusted closure errors. White points show LRUD inputs. Surfaces are interpolated. Unsuitable for navigation or dive planning.',
    'oe-hint',
  )
}
class Survey extends Modal {
  constructor(app, preferred, el, btn) {
    super(app)
    Object.assign(this, { preferred, el, btn })
  }
  onClose() {
    this.closed = true
    this.contentEl.replaceChildren()
  }
  async onOpen() {
    const { contentEl: c, app, el, btn } = this
    this.modalEl.classList.add('oe-karst', 'oe-survey')
    this.setTitle('3D survey viewer')
    if (!(app.vault.adapter instanceof FileSystemAdapter))
      return el(c, 'p', 'A desktop vault is required.')
    let files
    try {
      files = await t.library(app.vault)
    } catch {
      return el(c, 'p', 'Unable to list surveys. Check the attachment folder.')
    }
    if (this.closed) return
    const header = el(c, 'div', '', 'oe-bar')
    const picker = el(header, 'select')
    picker.setAttribute('aria-label', 'TML survey')
    el(
      picker,
      'option',
      'Choose a TML survey · ' +
        files.length +
        (files.length === 1 ? ' file' : ' files'),
    )
    for (const file of files) el(picker, 'option', file)
    const body = el(c, 'div')
    let token = 0
    btn(header, 'Try LRUD demo', () => {
      token++
      picker.selectedIndex = 0
      body.replaceChildren()
      el(body, 'strong', 'Fictional Lantern survey · demonstration only')
      const bytes = require('./survey-demo.cjs').archive(true)
      const data = t.solve(
        t.parse(t.unpack(bytes), c.ownerDocument.defaultView.DOMParser),
      )
      viewer(
        body,
        data,
        el,
        btn,
        require('./lrud').localStore({}, bytes),
        app,
        { bytes },
      )
    })
    picker.onchange = async () => {
      const n = ++token,
        file = files[picker.selectedIndex - 1]
      body.replaceChildren()
      if (!file) return
      el(body, 'p', 'Reading local survey…')
      try {
        const bytes = await t.read(app.vault, file)
        if (this.closed || token !== n) return
        const data = t.solve(
          t.parse(t.unpack(bytes), c.ownerDocument.defaultView.DOMParser),
        )
        body.replaceChildren()
        viewer(
          body,
          data,
          el,
          btn,
          require('./lrud').localStore(app, bytes),
          app,
          { bytes, file },
        )
      } catch (e) {
        if (!this.closed && token === n) {
          body.replaceChildren()
          el(
            body,
            'p',
            e.code
              ? 'Could not read this archive. Check its format and file access.'
              : e.message,
            'oe-issues',
          )
        }
      }
    }
    if (files.includes(this.preferred)) {
      picker.selectedIndex = files.indexOf(this.preferred) + 1
      await picker.onchange()
    } else
      el(
        body,
        'p',
        'Choose a file to reconstruct its station centreline in memory. No upload or changes to the survey.',
        'oe-hint',
      )
  }
}
function linked(modal, node, el, btn) {
  const files = node.edges
    .filter((e) => e.group === 'Surveys' && t.eligible(e.to.path))
    .map((e) => e.to.path)
  modal.close()
  new Survey(modal.app, files.length === 1 ? files[0] : null, el, btn).open()
}
module.exports = { Survey, linked, rotate }
