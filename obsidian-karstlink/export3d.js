const { homedir } = require('os')
const { generate } = require('./gltf')
const { saveFiles } = require('./core')
const { read } = require('./tml')
function review({ app, part, store, state, el, btn, container, source }) {
  const { file, bytes } = source
  const demo = !file
  const assumed = state.assumed
  const spans = state.model.spans.length
  const sections = state.model.sections.size
  const legs = part.stations.length - 1
  const start = part.start
  const root = app.vault.adapter.getBasePath()
  container.replaceChildren()
  const box = el(container, 'div', '', 'oe-export')
  const close = () => container.replaceChildren()
  const heading = el(box, 'div', '', 'oe-bar')
  el(heading, 'strong', 'Export 3D model · Start ' + start)
  const cancel = btn(heading, 'Close', close)
  function blocked(msg) {
    el(box, 'p', msg, 'oe-issues')
  }
  if (state.preview && !assumed)
    return blocked('Apply a hypothetical profile or leave preview mode first.')
  if (assumed && !spans)
    return blocked(
      'No spans can be modelled. Leave preview mode for centreline export.',
    )
  if (!legs && !sections) return blocked('This start has no usable geometry.')
  el(
    box,
    'p',
    (demo ? 'Fictional example. ' : '') +
      'One start, local metres. No geographic origin, file paths or note text. Only applied dimensions are used. Display toggles and camera position do not change this export.',
    'oe-hint',
  )
  if (assumed)
    blocked(
      'HYPOTHETICAL · L/R/U/D ' +
        assumed.join(' / ') +
        ' m. Walls are based on one assumed profile throughout.',
    )
  else if (!spans)
    blocked(
      'No passage spans. Add LRUD at adjacent stations, use a hypothetical preview, or export guides only.',
    )
  const chooser = el(box, 'label', 'Format ')
  const format = el(chooser, 'select')
  format.setAttribute('aria-label', '3D format')
  for (const [v, label] of [
    ['glb', 'GLB · single binary'],
    ['gltf', 'glTF · embedded data'],
    ['both', 'Both formats'],
  ])
    el(format, 'option', label).value = v
  function field(label, checked = false, disabled = false) {
    const row = el(box, 'label')
    const input = el(row, 'input')
    input.type = 'checkbox'
    input.checked = checked
    input.disabled = disabled
    row.append(' ' + label)
    return input
  }
  const surface = field(
    (assumed ? 'Hypothetical' : 'Interpolated') +
      ' passage · ' +
      spans +
      ' spans, ' +
      state.model.gaps.length +
      ' open legs',
    !!spans,
    !spans || !!assumed,
  )
  const line = field(
    'Centreline guide · ' + legs + ' legs (3.5 cm display radius)',
    !spans && !!legs,
    !legs,
  )
  const samples = field(
    'LRUD input markers · 6 cm display radius',
    !legs && !!sections,
    !sections || !!assumed,
  )
  const sidecar = field(
    'Speleonaut prototype JSON · station IDs, local geometry, closures and applicable LRUD data',
  )
  el(
    box,
    'p',
    'New folder under ' +
      homedir() +
      '. Check device sync and sharing permissions. Relative geometry can identify sites. No upload.',
    'oe-hint',
  )
  const consent = field(
    assumed
      ? 'I understand this is hypothetical and approve this local export.'
      : 'I have reviewed the geometry and approve this local export.',
  )
  const status = el(box, 'div', '', 'oe-issues')
  status.setAttribute('role', 'status')
  const save = btn(
    box,
    'Export locally',
    async () => {
      if (!consent.checked || save.disabled) return
      save.disabled = cancel.disabled = true
      const inputs = [format, surface, line, samples, sidecar, consent]
      inputs.forEach((input) => (input.disabled = true))
      try {
        const files = generate(part, store.values, {
          demo,
          format: format.value,
          surface: surface.checked,
          line: line.checked,
          samples: samples.checked,
          sidecar: sidecar.checked,
          assumed,
          confirmAssumed: !!assumed,
        })
        if (!demo && !(await read(app.vault, file)).equals(bytes))
          throw Error('The survey changed. Reopen it before exporting.')
        if (!store.current())
          throw Error('Local measurements changed. Reopen the survey.')
        if (!box.isConnected || assumed !== state.assumed) return
        const dest = await saveFiles(root, files, homedir(), Object.keys(files))
        box.replaceChildren()
        el(box, 'strong', 'Exported ' + Object.keys(files).join(', '))
        el(box, 'code', dest)
        btn(box, 'Copy folder path', () => navigator.clipboard.writeText(dest))
        btn(box, 'Done', close)
      } catch (err) {
        cancel.disabled = false
        status.textContent = err.code
          ? 'Check file access and look for an incomplete export. Close and review again.'
          : err.message
      }
    },
    'mod-cta',
  )
  const update = () => {
    save.disabled =
      !consent.checked || !(surface.checked || line.checked || samples.checked)
  }
  for (const item of [format, surface, line, samples, sidecar])
    item.onchange = () => {
      consent.checked = false
      update()
    }
  consent.onchange = update
  update()
}
module.exports = { review }
