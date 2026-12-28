const meta = require('./metadata')
const { MarkdownView, Notice } = require('obsidian')
const pretty = (s) =>
  s.replaceAll('_', ' ').replace(/^./, (x) => x.toUpperCase())
async function edit(modal, row, el, btn) {
  const { app, contentEl: c } = modal
  const back = () => modal.list()
  const failure = (message) => {
    c.replaceChildren()
    el(c, 'p', message, 'oe-issues')
    btn(c, 'Return to review', back)
    btn(c, 'Rescan', () => modal.load())
  }
  if (!meta.editable(row))
    return failure(
      'Read-only. Editing requires schema version 1 and a unique record ID.',
    )
  const file = app.vault.getFileByPath(row.file)
  if (!file) return failure('Record unavailable.')
  c.replaceChildren()
  el(c, 'p', 'Reading saved metadata…')
  let original, data
  try {
    original = await app.vault.read(file)
    data = meta.read(original, row)
  } catch {
    return failure(
      'The saved record changed or has unsupported metadata. Rescan before editing.',
    )
  }
  if (modal.closed) return
  const targets = modal.rows.filter((r) => meta.editable(r) && r.id !== row.id)
  const names = new Map(targets.map((r) => [r.id, r.title || r.file]))
  const draft = {}
  for (const key of Object.keys(meta.fields)) draft[key] = meta.get(data, key)
  const describe = (v) =>
    [v]
      .flat()
      .map((x) => (names.has(x) ? names.get(x) + ' · ' + x : x))
      .join(', ') || '—'
  const heading = (title) => {
    c.replaceChildren()
    el(c, 'h3', title + ' · ' + (row.title || file.basename))
    el(c, 'div', row.id, 'oe-hint')
  }
  function relation(parent, key, label) {
    const group = el(parent, 'div', '', 'oe-link')
    el(group, 'strong', label)
    const chips = el(group, 'div')
    const search = el(group, 'input')
    search.type = 'search'
    search.placeholder = 'Find by title or ID'
    search.setAttribute('aria-label', 'Find ' + label)
    const hits = el(group, 'div', '', 'oe-options')
    const many = meta.multi(key)
    function refresh() {
      search.value = ''
      chips.replaceChildren()
      hits.replaceChildren()
      for (const id of [draft[key]].flat().filter(Boolean)) {
        const b = btn(chips, describe(id) + ' ×', () => {
          draft[key] = many ? draft[key].filter((x) => x !== id) : ''
          refresh()
        })
        b.setAttribute('aria-label', 'Remove ' + describe(id))
      }
    }
    search.oninput = () => {
      hits.replaceChildren()
      const query = search.value.toLowerCase().trim()
      if (!query) return
      const options = targets.filter((r) => {
        if (key.endsWith('.entrances') && r.kind !== 'entrance') return false
        if (
          key.endsWith('.related_systems') &&
          !['karst_system', 'cave_system'].includes(r.kind)
        )
          return false
        if (
          key.endsWith('.part_of') &&
          draft.entity_type === 'entrance' &&
          !['underground_cavity', 'cave_system'].includes(r.kind)
        )
          return false
        return (
          ![draft[key]].flat().includes(r.id) &&
          describe(r.id).toLowerCase().includes(query)
        )
      })
      if (!options.length) el(hits, 'span', 'No matching records', 'oe-hint')
      for (const r of options.slice(0, 8))
        btn(hits, describe(r.id), () => {
          draft[key] = many ? [...draft[key], r.id] : r.id
          refresh()
        })
      if (options.length > 8)
        el(
          hits,
          'span',
          'Showing 8 of ' +
            options.length +
            ' · Keep typing to narrow results.',
          'oe-hint',
        )
    }
    refresh()
  }
  function form() {
    heading('Edit metadata')
    const pane = el(c, 'div', '', 'oe-form')
    el(
      pane,
      'p',
      'KarstLink fields only. Website categories and links on other notes stay unchanged.',
      'oe-hint',
    )
    let group
    for (const [key, label] of Object.entries(meta.fields)) {
      if (
        key === 'entity_type' ||
        key === 'relationships.part_of' ||
        key === 'provenance.contributor' ||
        key === 'permissions.licence'
      ) {
        group = el(pane, 'section', '', 'oe-grid')
        if (key === 'relationships.part_of')
          el(
            group,
            'p',
            'Relationships · Select saved records in this folder. Click × to remove a link.',
            'oe-hint',
          )
        if (key === 'permissions.licence')
          el(
            group,
            'p',
            'Sharing · Keep on hold until rights are confirmed. Exports always omit coordinates.',
            'oe-hint',
          )
      }
      if (key.startsWith('relationships.')) {
        relation(group, key, label)
        continue
      }
      const field = el(group, 'label', label)
      const values = meta.choices[key]
      const control = el(field, values ? 'select' : 'input')
      control.name = key
      if (values) {
        for (const v of new Set([...values, draft[key]])) {
          const option = el(control, 'option', v ? pretty(v) : 'Unset')
          option.value = v
        }
      } else
        control.placeholder = key.endsWith('.licence')
          ? 'https://…'
          : 'Public contributor name or group'
      control.value = draft[key]
      control.onchange = control.oninput = () => {
        draft[key] = control.value.trim()
      }
    }
    const message = el(c, 'div', '', 'oe-issues')
    message.setAttribute('role', 'alert')
    const bar = el(c, 'div', '', 'oe-bar')
    btn(bar, 'Cancel', back)
    btn(
      bar,
      'Preview changes',
      () => {
        try {
          preview(meta.plan(original, row, modal.rows, draft))
        } catch (e) {
          message.textContent = e.message
        }
      },
      'mod-cta',
    )
  }
  function preview(result) {
    heading('Review changes')
    const pane = el(c, 'div', '', 'oe-form')
    for (const { label, old, value } of result.changes) {
      const line = el(pane, 'article')
      el(line, 'strong', label)
      el(line, 'div', describe(old) + ' → ' + describe(value))
    }
    el(
      pane,
      'p',
      result.reasons.length
        ? 'Record checks · ' + result.reasons.join(' · ')
        : 'Record checks passed. Folder checks run again after saving.',
      'oe-hint',
    )
    el(
      pane,
      'p',
      'Save updates this note and clears export selections. Nothing is exported.',
    )
    let consent
    if (result.confirm) {
      const label = el(pane, 'label')
      consent = el(label, 'input')
      consent.type = 'checkbox'
      label.append(
        ' I have checked the rights, credit and disclosure settings for this record.',
      )
    }
    const bar = el(c, 'div', '', 'oe-bar')
    const previous = btn(bar, 'Back to editing', form)
    const save = btn(
      bar,
      'Save metadata',
      async () => {
        if (consent && !consent.checked) return
        save.disabled = previous.disabled = true
        try {
          await app.vault.process(file, (current) => {
            if (modal.closed || current !== original || file.path !== row.file)
              throw Error()
            app.workspace.iterateAllLeaves((leaf) => {
              const v = leaf.view
              if (
                v instanceof MarkdownView &&
                v.file?.path === row.file &&
                v.editor.getValue().replace(/\r\n/g, '\n') !==
                  original.replace(/\r\n/g, '\n')
              )
                throw Error()
            })
            return result.updated
          })
        } catch {
          return failure(
            'Save stopped. Check for unsaved edits or changes on disk, then rescan.',
          )
        }
        modal.picks.clear()
        new Notice('KarstLink metadata saved.')
        if (!modal.closed) await modal.load()
      },
      'mod-cta',
    )
    if (consent) {
      save.disabled = true
      consent.onchange = () => {
        save.disabled = !consent.checked
      }
    }
  }
  form()
}
module.exports = { edit }
