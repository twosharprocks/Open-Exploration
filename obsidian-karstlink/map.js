const { build } = require('./network')
const { project, parseGeometry, scene, sources, limit } = require('./geo')
const { Notice } = require('obsidian')
const metric = (n) =>
  n < 1000 ? Math.round(n) + ' m' : +(n / 1000).toFixed(2) + ' km'
const fmt = (s) => s.replaceAll('_', ' ')
function svg(parent, name, props, label) {
  const e = parent.ownerDocument.createElementNS(
    'http://www.w3.org/2000/svg',
    name,
  )
  for (const [k, v] of Object.entries(props)) e.setAttribute(k, v)
  if (label) e.textContent = label
  parent.append(e)
  return e
}
function show(modal, el, btn) {
  const { contentEl: c, app } = modal
  const nodes = build(modal.rows, app.vault.getFiles())
  const located = nodes.filter((n) => n.links.point)
  let active =
    nodes.find((r) => r.file === modal.focus) ||
    located.find((r) => sources(r).length) ||
    located[0] ||
    nodes[0]
  let radius = 5000,
    offset = [0, 0],
    geometry,
    source,
    serial = 0,
    mode = 'Nearby'
  const enabled = new Set(['Nearby', 'Recorded', 'Survey'])
  const history = []
  modal.setTitle('Geographic explorer')
  c.replaceChildren()
  if (!active) {
    el(c, 'p', 'No visible records in this folder.')
    return
  }
  const bar = el(c, 'div', '', 'oe-bar')
  const back = btn(bar, '← Back', () => {
    const last = history.pop()
    radius = last.radius
    select(last.node, false)
  })
  const search = el(bar, 'input')
  search.type = 'search'
  search.placeholder = 'Find a cave, system or ID'
  search.setAttribute('aria-label', search.placeholder)
  btn(bar, 'Geometry sources', () => lookup(true))
  btn(bar, 'Relationships', () => {
    modal.focus = active.file
    modal.exploring = true
    require('./explorer').show(modal, el, btn)
  })
  btn(bar, 'Refresh', () => {
    modal.focus = active.file
    modal.load()
  })
  const hits = el(c, 'div', '', 'oe-hits')
  const body = el(c, 'div', '', 'oe-geo')
  const status = el(c, 'div', '', 'oe-hint')
  status.setAttribute('role', 'status')
  el(
    c,
    'div',
    'Local only · ' +
      located.length +
      ' of ' +
      nodes.length +
      ' records have coordinates. Proximity and relationship lines do not establish passages. Unsuitable for navigation or dive planning.',
    'oe-hint',
  )
  function lookup(only = false) {
    hits.replaceChildren()
    if (only) search.value = ''
    const q = search.value.toLowerCase().trim()
    const matches = nodes.filter((n) =>
      only
        ? sources(n).length
        : [n.title, n.file, n.id, ...n.links.aliases].some((x) =>
            x.toLowerCase().includes(q),
          ),
    )
    el(
      hits,
      'div',
      matches.length +
        (only ? ' records with linked geographic files' : ' results'),
      'oe-hint',
    )
    let i = 0
    function more() {
      for (const n of matches.slice(i, i + 24)) {
        const b = btn(hits, n.title, () => select(n))
        el(
          b,
          'small',
          [
            n.links.region,
            n.links.point ? 'Mapped' : 'No coordinates',
            sources(n).length + ' files',
          ]
            .filter(Boolean)
            .join(' · '),
        )
      }
      i += 24
      if (i < matches.length) {
        const next = btn(hits, 'Show more', () => {
          next.remove()
          more()
        })
      }
    }
    more()
  }
  search.oninput = search.onfocus = () => lookup()
  search.onkeydown = (e) => {
    if (e.key === 'Escape' && hits.childElementCount) {
      e.stopPropagation()
      hits.replaceChildren()
    }
  }
  function select(node, push = true) {
    if (push && node !== active) history.push({ node: active, radius })
    active = node
    serial++
    hits.replaceChildren()
    search.value = ''
    geometry = source = null
    offset = [0, 0]
    mode = 'Nearby'
    status.textContent = ''
    draw()
  }
  async function load(file) {
    const request = ++serial
    geometry = source = null
    offset = [0, 0]
    status.textContent = ''
    draw()
    if (!file) return
    status.textContent = 'Reading local geometry…'
    try {
      if (
        file.stat?.size > limit ||
        app.vault.getFileByPath(file.path) !== file
      )
        throw Error()
      const text = await app.vault.read(file)
      if (request !== serial || modal.closed || !body.isConnected) return
      const result = parseGeometry(
        file.path,
        text,
        c.ownerDocument.defaultView.DOMParser,
      )
      source = file
      geometry = result
      enabled.add('Survey')
      status.textContent =
        result.lines.length +
        ' separate lines · ' +
        result.points.length +
        ' points · ' +
        result.count +
        ' vertices · ' +
        result.skipped +
        ' incomplete lines skipped. Heights and depths omitted.'
      fit()
    } catch {
      if (request === serial)
        status.textContent =
          'Could not read this geometry. Check the link and format. Limit 4 MiB and 50,000 vertices.'
    }
  }
  function origin() {
    return active.links.point || geometry?.lines[0]?.[0] || geometry?.points[0]
  }
  function fit() {
    const data = scene(origin(), geometry)
    let extent = 0
    for (const line of [...data.lines, data.points])
      for (const [x, y] of line) extent = Math.max(extent, Math.hypot(x, y))
    offset = [0, 0]
    radius = Math.min(500000, Math.max(25, Math.ceil(extent * 1.1)))
    if (extent > 500000)
      status.textContent =
        'Some geometry is outside the 500 km local view. Check the source and coordinate frame.'
    draw()
  }
  function zoom(factor) {
    radius = Math.min(500000, Math.max(25, radius * factor))
    draw()
  }
  function draw() {
    body.replaceChildren()
    back.disabled = !history.length
    const top = el(body, 'div', '', 'oe-bar')
    el(top, 'strong', active.title)
    el(
      top,
      'span',
      [active.links.region, fmt(active.kind)].filter(Boolean).join(' · '),
      'oe-hint',
    )
    btn(top, '3D survey', () =>
      require('./survey').linked(modal, active, el, btn),
    )
    btn(top, 'Open note', async () => {
      const f = app.vault.getFileByPath(active.file)
      if (!f) return new Notice('Refresh to find the record.')
      modal.close()
      await app.workspace.getLeaf(false).openFile(f)
    })
    const files = sources(active)
    if (files.length) {
      const controls = el(body, 'div', '', 'oe-bar')
      const picker = el(controls, 'select')
      picker.setAttribute('aria-label', 'Local geometry')
      el(picker, 'option', 'Choose local geometry (' + files.length + ')')
      for (const f of files)
        el(picker, 'option', f.path.split('/').at(-1)).title = f.path
      picker.selectedIndex = files.indexOf(source) + 1
      picker.onchange = () => load(files[picker.selectedIndex - 1])
      if (geometry) btn(controls, 'Fit geometry', fit)
    }
    const center = origin()
    if (!active.links.point)
      el(
        body,
        'p',
        center
          ? 'Centred on the first geometry point. The record itself has no coordinates.'
          : 'No coordinates on this record. Choose a linked file or search for another record.',
        'oe-issues',
      )
    const linked = active.edges.filter((e) => e.group !== 'Surveys')
    const rel = new Map(linked.map((e) => [e.to, e]))
    if (!center) {
      for (const e of linked)
        btn(body, e.label + ' · ' + e.to.title, () => select(e.to))
      return
    }
    const nearby = located
      .filter((n) => n !== active)
      .map((n) => ({ n, ...project(center, n.links.point) }))
      .sort((a, b) => a.distance - b.distance)
    const tools = el(body, 'div', '', 'oe-bar oe-layers')
    for (const layer of ['Nearby', 'Recorded', 'Possible', 'Leads', 'Survey']) {
      const l = el(tools, 'label')
      const box = el(l, 'input')
      box.type = 'checkbox'
      box.checked = enabled.has(layer)
      box.onchange = () => {
        if (box.checked) enabled.add(layer)
        else enabled.delete(layer)
        draw()
      }
      l.append(' ' + layer)
    }
    const grid = el(body, 'div', '', 'oe-atlas')
    const left = el(grid, 'div')
    const map = svg(left, 'svg', {
      viewBox: '0 0 440 440',
      class: 'oe-chart',
      role: 'group',
      'aria-label': 'North-up local map. Drag to pan.',
    })
    const scale = 196 / radius
    const xy = (x, y) => [
      220 + (x - offset[0]) * scale,
      220 - (y - offset[1]) * scale,
    ]
    const [cx, cy] = xy(0, 0)
    const g = svg(map, 'g', {})
    for (let i = -2; i <= 2; i++) {
      const shift = 98 * i
      svg(g, 'path', {
        d:
          'M' +
          (cx + shift) +
          ' ' +
          (cy - 196) +
          'v392 M' +
          (cx - 196) +
          ' ' +
          (cy + shift) +
          'h392',
        class: 'oe-gridline',
      })
    }
    for (const d of [98, 196])
      svg(g, 'circle', { cx, cy, r: d, class: 'oe-ring' })
    svg(g, 'text', { x: cx + 5, y: cy - 101 }, metric(radius / 2))
    svg(g, 'text', { x: cx + 5, y: cy - 199 }, metric(radius))
    const inside = nearby.filter((p) => p.distance <= radius)
    const visible = inside.filter(
      (p) => enabled.has('Nearby') || enabled.has(rel.get(p.n)?.group),
    )
    for (const p of inside) {
      const edge = rel.get(p.n)
      if (!edge || !enabled.has(edge.group)) continue
      const [x, y] = xy(p.east, p.north)
      svg(g, 'line', {
        x1: cx,
        y1: cy,
        x2: x,
        y2: y,
        class: 'oe-edge oe-' + edge.group,
      })
    }
    if (geometry && enabled.has('Survey')) {
      const data = scene(center, geometry)
      for (const line of data.lines) {
        const points = line
          .map((p) =>
            xy(...p)
              .map((v) => v.toFixed(2))
              .join(','),
          )
          .join(' ')
        svg(g, 'polyline', { points, class: 'oe-track' })
      }
      for (const p of data.points) {
        const [x, y] = xy(...p)
        svg(g, 'circle', { cx: x, cy: y, r: 3, class: 'oe-fix' })
      }
    }
    const marks = new Map()
    const labels = []
    for (const p of visible) {
      const [x, y] = xy(p.east, p.north)
      const edge = rel.get(p.n)
      const category = enabled.has(edge?.group) ? edge.group : 'Nearby'
      const mark = svg(g, 'circle', {
        cx: x,
        cy: y,
        r: category === 'Nearby' ? 4 : 6,
        class: 'oe-dot oe-' + category,
      })
      svg(mark, 'title', {}, p.n.title + ' · ' + metric(p.distance))
      marks.set(p.n, mark)
      mark.onclick = () => {
        if (!dragged) select(p.n)
      }
      if (
        labels.length < 5 &&
        Math.abs(y - cy) > 17 &&
        labels.every((v) => Math.abs(v - y) > 18)
      ) {
        labels.push(y)
        const title = p.n.title
        svg(
          g,
          'text',
          {
            x: x + (x < 220 ? 8 : -8),
            y: y + 4,
            'text-anchor': x < 220 ? 'start' : 'end',
            class: 'oe-caption',
          },
          title.length > 20 ? title.slice(0, 19) + '…' : title,
        )
      }
    }
    svg(g, 'circle', { cx, cy, r: 8, class: 'oe-anchor' })
    svg(g, 'circle', { cx, cy, r: 3, fill: 'white' })
    svg(map, 'text', { x: 400, y: 22 }, '↑ N')
    let drag,
      dragged = false
    map.onpointerdown = (e) => {
      dragged = false
      drag = [e.clientX, e.clientY]
      if (e.target === map) map.setPointerCapture(e.pointerId)
    }
    map.onpointermove = (e) => {
      if (!drag || !e.buttons) return
      const dx = e.clientX - drag[0],
        dy = e.clientY - drag[1]
      if (Math.hypot(dx, dy) > 4) {
        dragged = true
        map.setPointerCapture(e.pointerId)
        g.setAttribute(
          'transform',
          'translate(' +
            (dx * 440) / map.clientWidth +
            ' ' +
            (dy * 440) / map.clientWidth +
            ')',
        )
      }
    }
    map.onpointerup = (e) => {
      if (drag && dragged) {
        const f = 440 / map.clientWidth / scale
        offset[0] -= (e.clientX - drag[0]) * f
        offset[1] += (e.clientY - drag[1]) * f
        draw()
      }
      drag = null
    }
    map.onpointercancel = () => {
      drag = null
      draw()
    }
    const controls = el(left, 'div', '', 'oe-bar')
    btn(controls, '−', () => zoom(2)).disabled = radius >= 500000
    btn(controls, '+', () => zoom(0.5)).disabled = radius <= 25
    el(controls, 'span', metric(radius) + ' radius')
    btn(controls, 'Recenter', () => {
      offset = [0, 0]
      draw()
    })
    const right = el(grid, 'div')
    const tabs = el(right, 'div', '', 'oe-bar oe-tabs')
    for (const label of ['Nearby', 'Linked']) {
      const b = btn(
        tabs,
        label + ' ' + (label === 'Nearby' ? inside.length : linked.length),
        () => {
          mode = label
          draw()
        },
      )
      b.setAttribute('aria-pressed', String(mode === label))
    }
    const list = el(right, 'div', '', 'oe-locations')
    const entries =
      mode === 'Nearby'
        ? inside
        : linked.map((e) => ({
            n: e.to,
            edge: e,
            ...(e.to.links.point ? project(center, e.to.links.point) : {}),
          }))
    if (!entries.length)
      el(
        list,
        'p',
        mode === 'Nearby'
          ? 'No other sites in range. Zoom out to widen the search.'
          : 'No recorded links.',
        'oe-hint',
      )
    let i = 0
    function more() {
      for (const p of entries.slice(i, i + 40)) {
        const edge = p.edge || rel.get(p.n)
        const b = btn(
          list,
          p.n.title,
          () => select(p.n),
          'oe-place oe-' + (edge?.group || 'Nearby'),
        )
        el(
          b,
          'small',
          [
            p.distance == null ? 'Unmapped' : metric(p.distance),
            edge?.label || fmt(p.n.kind),
          ].join(' · '),
        )
        b.title = edge?.sources.join(' · ') || p.n.file
        b.onmouseenter = b.onfocus = () =>
          marks.get(p.n)?.classList.add('oe-highlight')
        b.onmouseleave = b.onblur = () =>
          marks.get(p.n)?.classList.remove('oe-highlight')
      }
      i += 40
      if (i < entries.length) {
        const b = btn(list, 'Show more', () => {
          b.remove()
          more()
        })
      }
    }
    more()
    el(
      right,
      'div',
      'Green links are recorded. Orange dashes are hypotheses. Purple dots are shared-name leads. Cyan traces are source geometry.',
      'oe-hint',
    )
  }
  select(active, false)
}
module.exports = { show }
