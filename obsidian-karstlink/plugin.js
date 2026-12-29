const {
  Plugin,
  Modal,
  Notice,
  TFolder,
  FileSystemAdapter,
  MarkdownView,
} = require('obsidian')
const { edit } = require('./editor')
const { editable } = require('./metadata')
const { homedir } = require('os')
const { randomUUID, createHash } = require('crypto')
const { scan, select, graph, save, safeFolder, https } = require('./core')

function el(parent, tag, text = '', cls = '') {
  const item = parent.ownerDocument.createElement(tag)
  item.textContent = text
  item.className = cls
  parent.append(item)
  return item
}
function btn(parent, text, action, cls) {
  const b = el(parent, 'button', text, cls)
  b.onclick = action
  return b
}
class Review extends Modal {
  constructor(app, folder, focus) {
    super(app)
    this.root = app.vault.adapter.getBasePath()
    this.folder = folder
    this.focus = focus
    this.picks = new Map()
    this.base = ''
    this.query = ''
    this.filter = 'All'
    this.page = 0
  }
  onOpen() {
    this.modalEl.classList.add('oe-karst')
    this.setTitle('KarstLink · ' + this.folder)
    this.load()
  }
  onClose() {
    this.closed = true
    this.picks.clear()
    this.contentEl.replaceChildren()
  }
  async load(exporting = false) {
    const c = this.contentEl
    c.replaceChildren()
    const status = el(c, 'p', 'Validating saved notes…')
    try {
      const rows = await scan(
        this.root,
        this.folder,
        (i, n) => {
          if (this.closed) throw Error()
          status.textContent =
            (exporting ? 'Rechecking ' : 'Reading ') +
            i +
            ' of ' +
            n +
            ' notes…'
        },
        !!this.exploring,
      )
      if (this.closed) return
      if (!exporting) {
        this.rows = rows
        this.picks.clear()
        this.page = 0
        if (this.exploring === 'map')
          return require('./map').show(this, el, btn)
        if (this.exploring) return require('./explorer').show(this, el, btn)
        if (this.startEditor) {
          this.startEditor = false
          return await edit(
            this,
            rows.find((r) => r.file === this.focus),
            el,
            btn,
          )
        }
        return this.list()
      }
      const chosen = select(rows, this.picks)
      this.app.workspace.iterateAllLeaves((leaf) => {
        const v = leaf.view
        if (
          v instanceof MarkdownView &&
          this.picks.has(v.file?.path) &&
          createHash('sha256')
            .update(v.editor.getValue().replace(/\r\n/g, '\n'))
            .digest('hex') !== chosen.find((r) => r.file === v.file.path).saved
        )
          throw Error('Open note differs from disk. Save and review again.')
      })
      const dest = await save(this.root, graph(chosen, this.base))
      this.picks.clear()
      c.replaceChildren()
      el(c, 'h3', 'Exported ' + chosen.length + ' records')
      el(
        c,
        'p',
        'catalog.ttl and catalog.jsonld are in this folder. Nothing was uploaded.',
      )
      el(c, 'code', dest)
      btn(c, 'Copy folder path', () => navigator.clipboard.writeText(dest))
      btn(c, 'Done', () => this.close(), 'mod-cta')
    } catch (err) {
      if (this.closed) return
      c.replaceChildren()
      this.picks.clear()
      el(
        c,
        'p',
        err.code
          ? 'Check file access and look for an incomplete export.'
          : err.message,
      )
      btn(c, 'Scan again', () => this.load())
    }
  }
  list() {
    const c = this.contentEl
    c.replaceChildren()
    const ready = this.rows.filter((r) => !r.issues.length).length
    el(
      c,
      'p',
      this.rows.length +
        ' records  ·  ' +
        ready +
        ' eligible  ·  ' +
        (this.rows.length - ready) +
        ' blocked',
      'oe-summary',
    )
    const bar = el(c, 'div', '', 'oe-bar')
    const search = el(bar, 'input')
    search.type = 'search'
    search.placeholder = 'Search title, file or ID'
    search.setAttribute('aria-label', search.placeholder)
    search.value = this.query
    const filter = el(bar, 'select')
    filter.setAttribute('aria-label', 'Filter by status')
    const filters = {
      All: () => true,
      Eligible: (r) => !r.issues.length,
      Selected: (r) => this.picks.has(r.file),
      'On hold': (r) => r.issues.includes('Redistribution on hold'),
      'Check structure': (r) =>
        r.issues.some((s) => !/licence|credit|on hold|Unsupported/.test(s)),
      'Unsupported type': (r) => r.issues.includes('Unsupported entity_type'),
      'Licence or credit': (r) =>
        r.issues.some((s) => /licence|credit/.test(s)),
    }
    for (const label of Object.keys(filters)) el(filter, 'option', label)
    filter.value = this.filter
    btn(bar, 'Explore', () => {
      this.exploring = true
      this.load()
    })
    btn(bar, 'Rescan & clear', () => this.load())
    el(
      c,
      'p',
      'Saved notes only · No subfolders · Only version 1 records with unique IDs are editable. Closing clears approvals.',
      'oe-hint',
    )
    const results = el(c, 'div', '', 'oe-results')
    const footer = el(c, 'div', '', 'oe-bar')
    const draw = () => {
      results.replaceChildren()
      footer.replaceChildren()
      const match = this.rows.filter(
        (r) =>
          filters[this.filter](r) &&
          (!this.focus || r.file === this.focus) &&
          [r.title, r.id, r.file].some((v) =>
            v.toLowerCase().includes(this.query.toLowerCase()),
          ),
      )
      const pages = Math.max(1, Math.ceil(match.length / 20))
      this.page = Math.min(this.page, pages - 1)
      if (!match.length)
        el(
          results,
          'p',
          'No visible matches. Private notes and templates are excluded.',
        )
      for (const r of match.slice(this.page * 20, this.page * 20 + 20)) {
        const card = el(results, 'article')
        const head = el(card, 'div', '', 'oe-bar')
        el(head, 'strong', r.title || r.file.split('/').pop())
        if (editable(r))
          btn(head, 'Edit metadata', () => edit(this, r, el, btn))
        btn(head, 'Open note', () => {
          this.close()
          this.app.workspace.openLinkText(r.file, '', false)
        })
        el(card, 'div', [r.kind, r.id].filter(Boolean).join(' · '), 'oe-hint')
        if (r.issues.length) el(card, 'div', r.issues.join(' · '), 'oe-issues')
        else {
          el(
            card,
            'div',
            r.credit +
              ' · ' +
              r.licence +
              (r.parent ? ' · Parent ' + r.parent : ''),
          )
          const label = el(card, 'label')
          const box = el(label, 'input')
          box.type = 'checkbox'
          box.checked = this.picks.has(r.file)
          label.append(' Include this record')
          box.onchange = () => {
            if (box.checked) this.picks.set(r.file, r.hash)
            else this.picks.delete(r.file)
            if (this.filter === 'Selected') draw()
            else update()
          }
        }
      }
      results.scrollTop = 0
      const update = () => {
        review.textContent = 'Review export (' + this.picks.size + ')'
        review.disabled = !this.picks.size
      }
      if (this.focus)
        btn(footer, 'Show folder', () => {
          this.focus = null
          draw()
        })
      else {
        btn(footer, 'Previous', () => {
          this.page--
          draw()
        }).disabled = this.page === 0
        el(
          footer,
          'span',
          match.length + ' results · ' + (this.page + 1) + ' / ' + pages,
        )
        btn(footer, 'Next', () => {
          this.page++
          draw()
        }).disabled = this.page + 1 >= pages
      }
      const review = btn(
        footer,
        'Review export',
        () => this.preview(),
        'mod-cta',
      )
      update()
    }
    filter.onchange = () => {
      this.filter = filter.value
      this.page = 0
      draw()
    }
    search.oninput = () => {
      this.query = search.value
      this.page = 0
      draw()
    }
    draw()
  }
  preview() {
    let chosen
    try {
      chosen = select(this.rows, this.picks)
    } catch (err) {
      new Notice(err.message)
      return
    }
    const c = this.contentEl
    c.replaceChildren()
    el(c, 'h3', 'Review ' + chosen.length + ' records')
    el(
      c,
      'p',
      'Check titles, credits and IDs for sensitive information. Coordinates, bodies, attachments and partner IDs are excluded.',
    )
    const list = el(c, 'div', '', 'oe-results')
    for (const r of chosen) {
      const item = el(list, 'article')
      el(item, 'strong', r.title)
      el(
        item,
        'div',
        r.kind + ' · ' + r.id + (r.parent ? ' → ' + r.parent : ''),
      )
      el(item, 'div', r.credit + ' · ' + r.licence)
    }
    const label = el(c, 'label', 'Permanent HTTPS namespace')
    const input = el(label, 'input')
    input.placeholder = 'https://example.org/caves/'
    input.value = this.base
    input.type = 'url'
    input.oninput = () => {
      this.base = input.value.trim()
    }
    el(
      c,
      'p',
      'Create a new KarstLink folder under ' +
        homedir() +
        ' with Turtle and JSON-LD files. No upload.',
      'oe-hint',
    )
    const bar = el(c, 'div', '', 'oe-bar')
    btn(bar, 'Back', () => this.list())
    btn(
      bar,
      'Export locally',
      () => {
        if (!https(this.base) || !this.base.endsWith('/'))
          return new Notice('Enter a canonical HTTPS namespace ending in /.')
        this.load(true)
      },
      'mod-cta',
    )
  }
}
module.exports = class KarstLink extends Plugin {
  onload() {
    const open = (folder, focus, startEditor = false) => {
      if (
        !(this.app.vault.adapter instanceof FileSystemAdapter) ||
        !safeFolder(folder) ||
        !this.app.vault.getFolderByPath(folder)
      ) {
        new Notice(
          'Right-click a public notes folder in the file explorer to start a review.',
        )
        return
      }
      this.active?.close()
      this.active = new Review(this.app, folder, focus)
      this.active.exploring =
        startEditor === 'map' ? 'map' : startEditor === 'explore'
      this.active.startEditor = startEditor === true
      this.active.open()
    }
    this.addCommand({
      id: 'survey-3d',
      name: 'Open 3D survey viewer',
      callback: () => {
        this.active?.close()
        this.active = new (require('./survey').Survey)(
          this.app,
          this.app.workspace.getActiveFile()?.path,
          el,
          btn,
        )
        this.active.open()
      },
    })
    this.addCommand({
      id: 'geography',
      name: 'Explore nearby caves and surveys',
      callback: () => {
        const file = this.app.workspace.getActiveFile()
        if (file?.extension === 'md' && safeFolder(file.parent?.path))
          open(file.parent.path, file.path, 'map')
        else open('1 - Published', undefined, 'map')
      },
    })
    this.addCommand({
      id: 'explore',
      name: 'Explore cave relationships',
      callback: () => {
        const file = this.app.workspace.getActiveFile()
        if (file?.extension === 'md' && safeFolder(file.parent?.path))
          open(file.parent.path, file.path, 'explore')
        else open('1 - Published', undefined, 'explore')
      },
    })
    this.addCommand({
      id: 'review',
      name: 'Review and export published records',
      callback: () => open('1 - Published'),
    })
    this.addCommand({
      id: 'validate',
      name: 'Validate current record',
      callback: () => {
        const file = this.app.workspace.getActiveFile()
        if (file?.extension !== 'md')
          return new Notice('Open a public Markdown record first.')
        open(file.parent?.path, file.path)
      },
    })
    this.addCommand({
      id: 'edit-metadata',
      name: 'Edit current record metadata',
      callback: () => {
        const file = this.app.workspace.getActiveFile()
        if (file?.extension !== 'md')
          return new Notice('Open a public Markdown record first.')
        open(file.parent?.path, file.path, true)
      },
    })
    this.addCommand({
      id: 'copy-id',
      name: 'Copy a new record ID',
      callback: async () => {
        await navigator.clipboard.writeText(
          'ci-' + randomUUID().replaceAll('-', ''),
        )
        new Notice('New ID copied. Keep existing IDs unchanged.')
      },
    })
    this.registerEvent(
      this.app.workspace.on('file-menu', (menu, file) => {
        if (require('./tml').eligible(file.path))
          menu.addItem((item) =>
            item
              .setTitle('Open 3D survey viewer')
              .setIcon('box')
              .onClick(() => {
                this.active?.close()
                this.active = new (require('./survey').Survey)(
                  this.app,
                  file.path,
                  el,
                  btn,
                )
                this.active.open()
              }),
          )
        if (file instanceof TFolder && safeFolder(file.path))
          menu.addItem((item) =>
            item
              .setTitle('Explore nearby caves and surveys')
              .setIcon('map')
              .onClick(() => open(file.path, undefined, 'map')),
          )
        if (file instanceof TFolder && safeFolder(file.path))
          menu.addItem((item) =>
            item
              .setTitle('Explore cave relationships')
              .setIcon('git-fork')
              .onClick(() => open(file.path, undefined, 'explore')),
          )
        if (file instanceof TFolder && safeFolder(file.path))
          menu.addItem((item) =>
            item
              .setTitle('Review KarstLink records')
              .setIcon('list-checks')
              .onClick(() => open(file.path)),
          )
      }),
    )
  }
  onunload() {
    this.active?.close()
  }
}
