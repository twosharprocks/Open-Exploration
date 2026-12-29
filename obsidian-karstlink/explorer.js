const { build, system } = require('./network')
const { editable } = require('./metadata')
const { edit } = require('./editor')
const { Notice } = require('obsidian')
function show(modal, el, btn) {
  const { app, contentEl: c } = modal
  const nodes = build(modal.rows, app.vault.getFiles())
  modal.setTitle('Relationship explorer')
  const groups = ['Recorded', 'Surveys', 'Possible', 'Leads']
  let current =
    nodes.find((r) => r.file === modal.focus) ||
    nodes.find((r) => system(r) && r.edges.length) ||
    nodes[0]
  let page = 0,
    filter = 'All'
  const history = []
  function leave() {
    modal.exploring = false
    modal.focus = undefined
    modal.setTitle('KarstLink · ' + modal.folder)
  }
  c.replaceChildren()
  const toolbar = el(c, 'div', '', 'oe-bar')
  const back = btn(toolbar, '← Back', () => {
    const state = history.pop()
    current = state.current
    page = state.page
    filter = state.filter
    render()
  })
  const search = el(toolbar, 'input')
  search.type = 'search'
  search.placeholder = 'Find a cave, system or ID'
  search.setAttribute('aria-label', search.placeholder)
  const scope = el(toolbar, 'select')
  scope.setAttribute('aria-label', 'Browse records')
  for (const label of [
    'All records',
    'Systems',
    'Entrances',
    'With maps or surveys',
    'With possibilities',
    'With shared names',
  ])
    el(scope, 'option', label)
  btn(toolbar, 'Refresh', () => {
    modal.focus = current?.file
    modal.load()
  })
  btn(toolbar, 'Review', () => {
    leave()
    modal.list()
  })
  const hits = el(c, 'div', '', 'oe-hits')
  const panel = el(c, 'div', '', 'oe-panel')
  function go(r) {
    if (current && r !== current) history.push({ current, page, filter })
    current = r
    scope.selectedIndex = 0
    page = 0
    filter = 'All'
    render()
  }
  function lookup() {
    hits.replaceChildren()
    const q = search.value.trim().toLowerCase()
    const subset = nodes.filter((r) => {
      const has = (g) => r.edges.some((e) => e.group === g)
      return (
        [
          true,
          system(r),
          r.kind === 'entrance',
          has('Surveys'),
          has('Possible'),
          has('Leads'),
        ][scope.selectedIndex] &&
        [r.title, r.file, r.id, ...r.links.aliases, r.links.label].some((v) =>
          v.toLowerCase().includes(q),
        )
      )
    })
    let count = 0
    el(hits, 'div', subset.length + ' matching records', 'oe-hint')
    function more() {
      for (const r of subset.slice(count, count + 24)) {
        const b = btn(hits, r.title, () => go(r))
        el(
          b,
          'small',
          [
            r.links.region,
            r.kind.replaceAll('_', ' '),
            r.edges.length + ' links',
          ]
            .filter(Boolean)
            .join(' · '),
        )
        b.title = r.file
      }
      count += 24
      if (count < subset.length) {
        const next = btn(hits, 'Show more', () => {
          next.remove()
          more()
        })
      }
    }
    more()
  }
  search.oninput = search.onfocus = scope.onchange = lookup
  search.onkeydown = (e) => {
    if (e.key === 'Escape' && hits.childElementCount) {
      e.stopPropagation()
      hits.replaceChildren()
    }
  }
  if (!current) {
    el(panel, 'p', 'No visible records in this folder.')
    return
  }
  function render() {
    search.value = ''
    hits.replaceChildren()
    panel.replaceChildren()
    back.disabled = !history.length
    const heading = el(panel, 'div', '', 'oe-bar')
    el(heading, 'strong', current.title)
    btn(heading, 'Map', () => {
      modal.focus = current.file
      modal.exploring = 'map'
      require('./map').show(modal, el, btn)
    })
    btn(heading, '3D survey', () =>
      require('./survey').linked(modal, current, el, btn),
    )
    btn(heading, 'Open note', async () => {
      const file = app.vault.getFileByPath(current.file)
      if (!file) return new Notice('Record unavailable. Refresh the graph.')
      modal.close()
      await app.workspace.getLeaf(false).openFile(file)
    })
    if (editable(current))
      btn(heading, 'Edit metadata', () => {
        leave()
        modal.focus = current.file
        edit(modal, current, el, btn)
      })
    el(
      panel,
      'div',
      [current.kind.replaceAll('_', ' '), current.links.region, current.id]
        .filter(Boolean)
        .join(' · '),
      'oe-hint',
    )
    const tabs = el(panel, 'div', '', 'oe-bar oe-tabs')
    const subset = (g) =>
      current.edges.filter((e) => g === 'All' || e.group === g)
    for (const group of ['All', ...groups]) {
      const b = btn(
        tabs,
        (group === 'Surveys' ? 'Maps & surveys' : group) +
          ' ' +
          subset(group).length,
        () => {
          filter = group
          page = 0
          render()
        },
      )
      b.setAttribute('aria-pressed', String(filter === group))
    }
    const matches = subset(filter)
    const edges = matches.slice(page * 6, page * 6 + 6)
    if (!edges.length)
      el(
        panel,
        'p',
        current.edges.length
          ? 'No links in this category.'
          : 'No indexed links for this note. Search for another record or use the metadata editor to add a relationship.',
      )
    else {
      const map = el(panel, 'div', '', 'oe-map')
      const hub = el(map, 'div', '', 'oe-hub')
      el(hub, 'small', 'CURRENT RECORD')
      el(hub, 'strong', current.title)
      const svg = map.ownerDocument.createElementNS(
        'http://www.w3.org/2000/svg',
        'svg',
      )
      svg.setAttribute('viewBox', '0 0 100 ' + edges.length * 100)
      svg.setAttribute('preserveAspectRatio', 'none')
      svg.setAttribute('aria-hidden', 'true')
      el(map, 'div', '', 'oe-lines').append(svg)
      const stack = el(map, 'div', '', 'oe-stack')
      edges.forEach((edge, i) => {
        const { to, group, label, sources } = edge
        const path = svg.ownerDocument.createElementNS(svg.namespaceURI, 'path')
        const y = edges.length * 50,
          end = i * 100 + 50
        path.setAttribute(
          'd',
          'M0 ' + y + ' C55 ' + y + ' 45 ' + end + ' 100 ' + end,
        )
        path.setAttribute('class', 'oe-' + group)
        svg.append(path)
        const file = to.path
        const item = btn(
          stack,
          '',
          async () => {
            if (!file) return go(to)
            if (require('./tml').eligible(file)) {
              modal.close()
              new (require('./survey').Survey)(app, file, el, btn).open()
              return
            }
            if (app.vault.getFileByPath(file) !== to)
              return new Notice('File changed. Refresh the graph.')
            try {
              await app.workspace.getLeaf('tab').openFile(to)
              modal.close()
            } catch {
              new Notice('No viewer available for this file.')
            }
          },
          'oe-node oe-' + group,
        )
        el(item, 'small', label + (file ? ' ↗' : ''))
        el(item, 'strong', file ? file.split('/').at(-1) : to.title)
        el(item, 'span', sources.join(' • '))
        item.title = [file || to.file, ...sources].join('\n')
      })
    }
    if (matches.length > 6) {
      const foot = el(panel, 'div', '', 'oe-bar')
      btn(foot, 'Previous', () => {
        page--
        render()
      }).disabled = !page
      el(foot, 'span', page + 1 + ' / ' + Math.ceil(matches.length / 6))
      btn(foot, 'Next', () => {
        page++
        render()
      }).disabled = (page + 1) * 6 >= matches.length
    }
    el(
      panel,
      'p',
      'Solid lines show recorded references. Dashed lines show possibilities. Dotted lines show only a shared system name and region. None establish a traversable route.',
      'oe-hint',
    )
    if (current.missing)
      el(
        panel,
        'div',
        current.missing +
          ' references unavailable or ambiguous. Check the source note.',
        'oe-issues',
      )
  }
  render()
}
module.exports = { show }
