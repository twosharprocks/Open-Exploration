// Local-only indices. Never pass graph evidence to the RDF serializer.
const list = (x) =>
  (Array.isArray(x) ? x : [x]).filter((v) => typeof v === 'string' && v.trim())
const key = (s) => s.trim().normalize('NFC').toLowerCase()
const leaf = (s) => s.split('/').at(-1)
const bare = (s) => s.replace(/\.md$/i, '')
const unwrap = (s) =>
  s
    .trim()
    .replace(/^!?\[\[/, '')
    .replace(/\]\]$/, '')
    .split(/[|#]/)[0]
    .trim()
const safe = (s) =>
  s && !/private|unpublished|protected|[:\\]|(?:^|\/)\./i.test(s)
const system = (r) => ['cave_system', 'karst_system'].includes(r.kind)
function extract(data, raw) {
  const body = raw
    .toString('utf8')
    .replace(/\r\n/g, '\n')
    .split('\n---\n')
    .slice(1)
    .join('\n---\n')
  const rel = data.relationships || {}
  const refs = {}
  for (const field of [
    'part_of',
    'components',
    'entrances',
    'related_systems',
    'potential_connections',
  ]) {
    // A deliberate empty list in the new schema overrides a stale legacy link.
    refs[field] = list(Object.hasOwn(rel, field) ? rel[field] : data[field])
  }
  if (list(data.canonical_record).length) {
    refs.canonical_record = list(data.canonical_record)
    refs.part_of = []
  }
  const assets = list(data.experiences?.surveys).map((name) => ({
    name,
    label: 'Survey',
  }))
  let section = '',
    fence = '',
    label = list(data.system_name)[0]
  for (const line of body.split('\n')) {
    const mark = line.match(/^\s*(`{3,}|~{3,})/)?.[1]
    if (mark) {
      if (!fence) fence = mark
      else if (mark.startsWith(fence)) fence = ''
      continue
    }
    if (fence) continue
    const heading = line.match(/^(#{1,6})\s+(.+)$/)
    if (heading) {
      const name = heading[2].trim()
      if (
        /^(maps?|surveys?|survey data|maps? and surveys?)$/i.test(name) ||
        /\bMNemo Survey$/i.test(name)
      ) {
        section = /^map/i.test(name) ? 'Map' : 'Survey'
      } else section = ''
      continue
    }
    label ||= line.match(/^- \*\*System name:\*\*\s+(.+)$/i)?.[1]
    if (!section) continue
    for (const m of line.matchAll(
      /\[\[([^\]]+)\]\]|\[[^\]]*\]\(((?:[^()]|\([^()]*\))+)\)/g,
    )) {
      let name = m[1] || m[2]
      if (m[2])
        try {
          name = decodeURIComponent(name)
        } catch {
          continue
        }
      assets.push({ name, label: section })
    }
    const plain = line.match(
      /^(?:[-*] )?(?:[^:]+:\s*)?([^:\[\]]+\.(?:tml|kml|geojson|gpx|kmz|th2?|svx|3d|cave|tro|plt))\s*$/i,
    )
    if (plain) assets.push({ name: plain[1], label: section })
  }
  const region = list(data.region)[0] || list(data.country)[0]
  return {
    point: require('./geo').position(data.longitude, data.latitude),
    refs,
    assets,
    legacy: list(data['catalog-type'])[0]?.replaceAll('-', '_'),
    aliases: list(data.aliases),
    label:
      label &&
      region &&
      safe(unwrap(label)) &&
      safe(unwrap(region)) &&
      !/^(?:none|unknown|n\/a|unspecified|-)$/i.test(unwrap(label))
        ? unwrap(label)
        : '',
    region: region ? unwrap(region) : '',
  }
}
function unique(map, k, v) {
  if (k) map.set(k, map.has(k) && map.get(k) !== v ? null : v)
}
function build(rows, files = []) {
  const nodes = rows
    .filter((r) => r.links && !r.invalid && !r.hidden && safe(r.file))
    .map((r) => ({
      ...r,
      kind: r.kind || r.links.legacy || 'record',
      title: r.title || bare(leaf(r.file)),
      edges: [],
      missing: 0,
    }))
  const ids = new Map(),
    names = new Map(),
    paths = new Map(),
    attachments = new Map(),
    groups = new Map()
  for (const r of nodes) {
    if (r.id) ids.set(r.id, r.issues.includes('Duplicate ID') ? null : r)
    for (const name of [r.title, bare(leaf(r.file)), ...r.links.aliases])
      unique(names, key(name), r)
    paths.set(key(bare(r.file)), r)
    const { region, label } = r.links
    if (region && label) {
      const group = JSON.stringify([key(region), key(label)])
      if (!groups.has(group)) groups.set(group, [])
      groups.get(group).push(r)
    }
  }
  for (const f of files) {
    if (
      !safe(f.path) ||
      !/\.(?:pdf|jpe?g|png|webp|gif|tiff?|tml|kml|geojson|gpx|kmz|th2?|svx|3d|cave|tro|plt|dxf|svg|csv|dat|lox)$/i.test(
        f.path,
      )
    )
      continue
    unique(attachments, key(f.path), f)
    unique(attachments, key(leaf(f.path)), f)
  }
  function resolve(ref) {
    const name = unwrap(ref)
    if (!safe(name)) return
    if (!ref.includes('[[') && ids.has(name)) return ids.get(name)
    return (name.includes('/') ? paths : names).get(key(bare(name)))
  }
  function add(r, to, group, label, source) {
    if (r === to) return
    const old = r.edges.find(
      (e) => e.to === to && e.group === group && e.label === label,
    )
    if (old) {
      if (!old.sources.includes(source)) old.sources.push(source)
      return
    }
    r.edges.push({ to, group, label, sources: [source] })
  }
  for (const r of nodes) {
    for (const [field, refs] of Object.entries(r.links.refs))
      for (const ref of refs) {
        const to = resolve(ref)
        if (!to || r === to) {
          r.missing++
          continue
        }
        const evidence = r.title + ' · ' + field.replaceAll('_', ' ')
        if (field === 'canonical_record') {
          add(r, to, 'Recorded', 'Canonical record', evidence)
          add(to, r, 'Recorded', 'Companion record', evidence)
        } else if (
          field === 'components' ||
          field === 'part_of' ||
          field === 'entrances'
        ) {
          const [parent, child] = field === 'part_of' ? [to, r] : [r, to]
          const entrance = field === 'entrances' || child.kind === 'entrance'
          add(
            parent,
            child,
            'Recorded',
            entrance ? 'Entrance' : 'Component',
            evidence,
          )
          add(child, parent, 'Recorded', 'Parent', evidence)
        } else {
          const possible = field === 'potential_connections'
          for (const [a, b] of [
            [r, to],
            [to, r],
          ])
            add(
              a,
              b,
              possible ? 'Possible' : 'Recorded',
              possible ? 'Possible connection' : 'Related system',
              evidence,
            )
        }
      }
    for (const { name, label } of r.links.assets) {
      const ref = unwrap(name)
      if (!safe(ref)) {
        r.missing++
        continue
      }
      const file = attachments.get(key(ref))
      const to = file || resolve(name)
      if (!to || r === to) {
        r.missing++
        continue
      }
      add(r, to, 'Surveys', label, r.title + ' · ' + label)
      if (!file) add(to, r, 'Surveys', 'Survey for', r.title + ' · ' + label)
    }
  }
  for (const group of groups.values())
    for (const r of group)
      for (const to of group) {
        if (r !== to && !r.edges.some((e) => e.to === to))
          add(
            r,
            to,
            'Leads',
            'Shared system name',
            r.links.label + ' · ' + r.links.region,
          )
      }
  const order = ['Recorded', 'Surveys', 'Possible', 'Leads']
  for (const r of nodes)
    r.edges.sort(
      (a, b) =>
        order.indexOf(a.group) - order.indexOf(b.group) ||
        a.label.localeCompare(b.label),
    )
  return nodes.sort(
    (a, b) =>
      Number(system(b)) - Number(system(a)) ||
      b.edges.length - a.edges.length ||
      a.title.localeCompare(b.title),
  )
}
module.exports = { extract, build, system }
