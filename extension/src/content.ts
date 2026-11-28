// The fill engine (SPEC §15.4). Finds the fields on an application form, asks the app what goes in
// each, fills them the way typing or picking would, and marks what it did. The only buttons it clicks
// are Workday dropdowns (to choose an option); Submit, Next, Save and Continue and everything else stay
// with me. It never overwrites a field I typed in.
import {
  cleanLabel,
  type FieldInfo,
  type FieldPlan,
  type FieldType,
  looksSubmitted,
  saysAlreadyApplied,
  NEVER,
  type Plan,
  pickOption,
  sameOption,
  summary,
} from './core'

type Kind = 'input' | 'react' | 'native-select' | 'radios' | 'checkboxes' | 'file' | 'yesno' | 'autocomplete' | 'pick'
interface Found {
  info: FieldInfo
  kind: Kind
  els: HTMLElement[]
  mark: HTMLElement
}
interface Adapter {
  name: string
  /** The application form, or null while it isn't on the page (some appear after I click Apply). */
  form(): HTMLElement | null
  /** The question text for a field, from the system's own markup. */
  questionLabel(el: HTMLElement): string | null
  /** A stable key for the field (defaults to its name or id). */
  key?(el: HTMLElement): string | null
  /** Radios/checkboxes that answer one question (defaults to their name). */
  groupKey?(el: HTMLInputElement): string | null
  required?(el: HTMLElement): boolean | null
  /** Controls this system draws its own way (Ashby's Yes/No and type-ahead). */
  special?(el: HTMLElement): 'yesno' | 'autocomplete' | null
  skip?(el: HTMLElement): boolean
  /** Choices drawn as buttons (Workday dropdowns): opened only to choose the matching option. */
  pickers?(form: HTMLElement): HTMLElement[]
  /** Account pages (sign in / create account): the extension fills nothing there. */
  accountPage?(): boolean
  /** Wait after attaching the resume (Lever reads it and fills fields itself). */
  afterResumeMs: number
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))
const text = (el: Element | null | undefined) => (el?.textContent ?? '').replace(/\s+/g, ' ').trim()

const greenhouse: Adapter = {
  name: 'greenhouse',
  form: () => document.querySelector<HTMLElement>('form#application-form, form#application_form, form.application--form'),
  questionLabel: (el) => {
    const group = el.closest('[role=group][aria-labelledby]')
    if (group) return text(document.getElementById(group.getAttribute('aria-labelledby')!))
    return null
  },
  afterResumeMs: 300,
}

const lever: Adapter = {
  name: 'lever',
  form: () => document.querySelector<HTMLElement>('form#application-form, form.application-form'),
  questionLabel: (el) => {
    const li = el.closest('li.application-question')
    const lab = li?.querySelector('.application-label')
    if (!lab) return null
    const clone = lab.cloneNode(true) as HTMLElement
    clone.querySelectorAll('.required').forEach((r) => r.remove())
    return text(clone)
  },
  afterResumeMs: 4000,
}

const ashbyEntry = (el: Element) => el.closest<HTMLElement>('[data-field-path]')
const ashby: Adapter = {
  name: 'ashby',
  form: () => {
    // The smallest element holding every question (the EEO survey sits in its own section).
    const entries = [...document.querySelectorAll<HTMLElement>('.ashby-application-form-field-entry, [data-field-path]')]
    if (!entries.length) return null
    let root: HTMLElement | null = entries[0]
    while (root && !entries.every((e) => root!.contains(e))) root = root.parentElement
    return root
  },
  questionLabel: (el) => {
    const t = ashbyEntry(el)?.querySelector('.ashby-application-form-question-title')
    return t ? text(t) : null
  },
  key: (el) => ashbyEntry(el)?.dataset.fieldPath ?? null,
  groupKey: (el) => ashbyEntry(el)?.dataset.fieldPath ?? el.name,
  required: (el) => /_required/.test(ashbyEntry(el)?.querySelector('.ashby-application-form-question-title')?.className ?? ''),
  special: (el) => {
    if (el.matches('input[type=checkbox]') && el.closest('.ashby-application-form-input-yesno')) return 'yesno'
    if (el.matches('[role=combobox].ashby-application-form-input-autocomplete')) return 'autocomplete'
    return null
  },
  // Texting consent is mine to give, never the extension's.
  skip: (el) => (el as HTMLInputElement).name === 'communicationConsent',
  afterResumeMs: 1500,
}

const WD_FIELD = '[data-automation-id^="formField-"]'
const WD_ACCOUNT = '[data-automation-id=signInContent], [data-automation-id=createAccountSubmitButton], [data-automation-id=signInSubmitButton]'
const workday: Adapter = {
  name: 'workday',
  accountPage: () => !!document.querySelector(WD_ACCOUNT) || [...document.querySelectorAll('input[type=password]')].some((i) => i.getClientRects().length),
  form: () => {
    const page = document.querySelector<HTMLElement>('[data-automation-id=applyFlowPage]')
    if (!page || workday.accountPage!()) return null
    return page.querySelector(`${WD_FIELD}, input, textarea`) ? page : null
  },
  questionLabel: (el) => {
    const f = el.closest(WD_FIELD)
    const l = f?.querySelector('label, legend')
    return l ? text(l) : null
  },
  key: (el) => el.getAttribute('data-automation-id') || el.closest(WD_FIELD)?.getAttribute('data-automation-id')?.replace(/^formField-/, '') || null,
  pickers: (form) => [...form.querySelectorAll<HTMLElement>(`${WD_FIELD} button[aria-haspopup=listbox]`)],
  afterResumeMs: 4000, // Workday reads the resume and fills fields itself
}

const APPLICATION_HINT = /e-?mail|first.?name|last.?name|full.?name|resume|\bcv\b/i
/** Any other application form: the form with the most fields that looks like an application. */
const generic: Adapter = {
  name: 'generic',
  // Checkboxes for one question often share a name stem (JazzHR: question-123-1, question-123-2).
  groupKey: (el) => {
    const stem = el.name.replace(/[-_]\d+$/, '')
    if (stem === el.name) return el.name
    const form = el.form ?? document
    return [...form.querySelectorAll<HTMLInputElement>(`input[type=${el.type}]`)].some((o) => o !== el && o.name.startsWith(stem) && o.name !== el.name) ? stem : el.name
  },
  form: () => {
    // A <form>, or (sites that don't use one, like Rippling) the dialog or main area holding the fields.
    const forms = [...document.querySelectorAll<HTMLElement>('form'),
      ...[document.querySelector<HTMLElement>('[role=dialog]'), document.querySelector<HTMLElement>('main')].filter(
        (x): x is HTMLElement => !!x && !x.closest('form') && !x.querySelector('form'))]
    const fillable = (f: HTMLElement) => f.querySelectorAll('input:not([type=hidden]):not([type=submit]):not([type=button]), textarea, select')
    const looksLikeApplication = (f: HTMLElement) =>
      [...fillable(f)].some((i) => APPLICATION_HINT.test(['name', 'id', 'autocomplete', 'aria-label', 'placeholder'].map((a) => i.getAttribute(a) ?? '').join(' ') +
        ` ${(i as HTMLInputElement).labels?.[0]?.textContent ?? ''}`))
    return forms.filter((f) => fillable(f).length >= 4 && looksLikeApplication(f)).sort((a, b) => fillable(b).length - fillable(a).length)[0] ?? null
  },
  questionLabel: (el) => {
    if (el.matches('input[type=file]')) {
      // Upload boxes: the first line of text in the nearest box around the input ("Resume*").
      for (let box = el.parentElement, i = 0; box && i < 5; box = box.parentElement, i++) {
        const first = (box.innerText ?? '').split('\n').map((t) => t.trim()).find((t) => t && !/^(choose|select|drop|no file|browse|upload|attach)\b|try (uploading )?again|error|failed|invalid|too large/i.test(t))
        if (first && !NOT_A_LABEL.test(first)) return first
      }
      return null
    }
    if (!el.matches('input[type=radio], input[type=checkbox]')) return null
    const legend = el.closest('fieldset')?.querySelector('legend')
    if (legend) return text(legend)
    // The nearest heading-like label above the group that isn't one of the options.
    for (let box = el.parentElement; box && box !== document.body; box = box.parentElement) {
      const lab = [...box.querySelectorAll('label, legend, .label, [class*=label]')].find((l) => !l.contains(el) && !l.querySelector('input'))
      if (lab && text(lab)) return text(lab)
    }
    return null
  },
  afterResumeMs: 1500,
}

const SYSTEM_HOSTS: [RegExp, Adapter][] = [
  [/(^|\.)greenhouse\.io$/, greenhouse],
  [/(^|\.)lever\.co$/, lever],
  [/(^|\.)ashbyhq\.com$/, ashby],
  [/(^|\.)myworkday(jobs|site)\.com$/, workday],
]

function adapterFor(host: string): Adapter {
  return SYSTEM_HOSTS.find(([re]) => re.test(host))?.[1] ?? generic
}

// --- talking to the service worker and the page helper ----------------------------------------------------

function bg<T>(msg: Record<string, unknown>): Promise<T> {
  return new Promise((resolve, reject) => {
    chrome.runtime.sendMessage(msg, (res) => {
      const err = chrome.runtime.lastError
      if (err) return reject(new Error(err.message))
      if (res && res.error) return reject(new Error(res.error))
      resolve(res as T)
    })
  })
}

let seq = 0
function pageCall<T>(req: Record<string, unknown>, timeoutMs = 15000): Promise<T | null> {
  const id = `ap${++seq}`
  return new Promise((resolve) => {
    const done = (e: Event) => {
      try {
        const msg = JSON.parse((e as CustomEvent<string>).detail)
        if (msg.id !== id) return
        window.removeEventListener('autopilot:res', done)
        resolve(msg.res as T)
      } catch {
        /* not ours */
      }
    }
    window.addEventListener('autopilot:res', done)
    window.dispatchEvent(new CustomEvent('autopilot:req', { detail: JSON.stringify({ ...req, id }) }))
    setTimeout(() => {
      window.removeEventListener('autopilot:res', done)
      resolve(null)
    }, timeoutMs)
  })
}

// --- finding fields --------------------------------------------------------------------------------------

const keyOf = (el: HTMLElement, adapter: Adapter) => adapter.key?.(el) || el.getAttribute('name') || el.id || ''
let autoKey = 0
function tag(el: HTMLElement, key: string) {
  if (!el.dataset.autopilotKey) el.dataset.autopilotKey = key || `field-${++autoKey}`
  return el.dataset.autopilotKey
}

const NOT_A_LABEL = /^(attach|svgs not supported.*|file[-_ ]?input|textbox|input|search|choose file)$/i

// Status text that some sites list among a field's labels (Rippling: "Total 0 file selected").
const LABEL_NOISE = /^total \d+ files? selected$|^no file chosen$/i

function labelFor(el: HTMLElement, adapter: Adapter): string {
  // The field's own labels, or those of the <label> wrapped around it (Rippling's upload box).
  const byIds = el.getAttribute('aria-labelledby') ?? el.closest('label[aria-labelledby]')?.getAttribute('aria-labelledby')
  if (byIds) {
    const t = byIds
      .split(/\s+/)
      .map((id) => text(document.getElementById(id)))
      .filter((x) => x && !LABEL_NOISE.test(x))
      .join(' ')
    if (t) return t
  }
  const aria = el.getAttribute('aria-label')
  if (aria && !NOT_A_LABEL.test(aria)) return aria
  const q = adapter.questionLabel(el)
  if (q) return q
  if (el.id) {
    const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`)
    if (l && text(l) && !NOT_A_LABEL.test(text(l))) return text(l)
  }
  const wrap = el.closest('label')
  if (wrap && text(wrap)) return text(wrap)
  return el.getAttribute('placeholder') || el.getAttribute('name') || el.id || ''
}

function requiredOf(el: HTMLElement, label: string, adapter: Adapter): boolean {
  const own = adapter.required?.(el)
  if (own) return true
  if ((el as HTMLInputElement).required || el.getAttribute('aria-required') === 'true') return true
  const group = el.closest('[aria-required]')
  if (group?.getAttribute('aria-required') === 'true') return true
  const li = el.closest('li.application-question')
  return !!li?.querySelector('.application-label .required') || /(^\s*\*)|([*✱]\s*$)/.test(label)
}

function visibleBox(el: HTMLElement): HTMLElement {
  return (
    el.closest<HTMLElement>('.select__control, .select-shell, .ashby-application-form-input-yesno') ??
    el.closest<HTMLElement>('.file-upload, li.application-question, .field-wrapper, [data-field-path]') ??
    el
  )
}

function optionLabel(i: HTMLInputElement): string {
  const byFor = i.id ? document.querySelector(`label[for="${CSS.escape(i.id)}"]`) : null
  return text(byFor) || text(i.closest('label')) || i.value || i.name
}

async function discover(form: HTMLElement, adapter: Adapter): Promise<Found[]> {
  const out: Found[] = []
  const groups = new Map<string, HTMLInputElement[]>()
  const controls = form.querySelectorAll<HTMLElement>('input, textarea, select')
  for (const el of controls) {
    const input = el as HTMLInputElement
    const type = (input.type || el.tagName).toLowerCase()
    const key = keyOf(el, adapter)
    if (['hidden', 'submit', 'button', 'image', 'reset', 'password', 'search'].includes(type)) continue
    if (NEVER.test(key) || NEVER.test(input.name ?? '') || NEVER.test(el.className) || el.closest('.iti__dropdown-content, .iti__country-list')) continue
    if (adapter.skip?.(el)) continue
    if (/requiredInput/.test(el.className)) continue
    const special = adapter.special?.(el)
    if (el.getAttribute('aria-hidden') === 'true' && type !== 'file' && !special) continue
    // Fields I can't see aren't mine to fill (file inputs and Ashby's Yes/No box are drawn by other elements).
    if (type !== 'file' && !special && !el.getClientRects().length && !el.closest('.select-shell')) continue
    const label = cleanLabel(labelFor(el, adapter))
    if (special === 'yesno') {
      const k = tag(el, key)
      out.push({ info: { key: k, label, type: 'radio', required: requiredOf(el, label, adapter), options: ['Yes', 'No'] }, kind: 'yesno', els: [el], mark: visibleBox(el) })
      continue
    }
    if (special === 'autocomplete') {
      const k = tag(el, key)
      out.push({ info: { key: k, label, type: 'search', required: requiredOf(el, label, adapter) }, kind: 'autocomplete', els: [el], mark: visibleBox(el) })
      continue
    }
    if (type === 'radio' || type === 'checkbox') {
      const g = adapter.groupKey?.(input) || input.name || key
      const list = groups.get(g) ?? []
      list.push(input)
      groups.set(g, list)
      continue
    }
    const k = tag(el, key)
    if (el.getAttribute('role') === 'combobox') {
      const meta = await pageCall<{ found: boolean; multi: boolean; async: boolean; options: string[] }>({ op: 'options', key: k }, 6000)
      if (!meta?.found) unready.add(k)
      else unready.delete(k)
      const t: FieldType = !meta?.found ? 'select' : meta.async ? 'search' : meta.multi ? 'multi_select' : 'select'
      // A dropdown React hasn't wired up yet is never typed into; the next pass picks it up.
      out.push({ info: { key: k, label, type: t, required: requiredOf(el, label, adapter), options: meta?.found && !meta.async ? meta.options : [] }, kind: 'react', els: [el], mark: visibleBox(el) })
      continue
    }
    if (type === 'file') {
      out.push({ info: { key: k, label, type: 'file', required: requiredOf(el, label, adapter) }, kind: 'file', els: [el], mark: visibleBox(el) })
    } else if (el.tagName === 'SELECT') {
      const sel = el as HTMLSelectElement
      const options = [...sel.options].filter((o) => o.value !== '').map((o) => o.text.trim())
      out.push({ info: { key: k, label, type: sel.multiple ? 'multi_select' : 'select', required: requiredOf(el, label, adapter), options }, kind: 'native-select', els: [el], mark: el })
    } else {
      out.push({ info: { key: k, label, type: el.tagName === 'TEXTAREA' ? 'textarea' : 'text', required: requiredOf(el, label, adapter) }, kind: 'input', els: [el], mark: el })
    }
  }
  for (const el of adapter.pickers?.(form) ?? []) {
    const label = cleanLabel(labelFor(el, adapter))
    const k = tag(el, keyOf(el, adapter))
    out.push({ info: { key: k, label, type: 'select', required: requiredOf(el, label, adapter), options: [] }, kind: 'pick', els: [el], mark: el.closest<HTMLElement>(WD_FIELD) ?? el })
  }
  for (const [name, inputs] of groups) {
    const first = inputs[0]
    const k = tag(first, name)
    inputs.forEach((i) => (i.dataset.autopilotKey = k))
    const label = cleanLabel(adapter.questionLabel(first) ?? (first.closest('fieldset')?.querySelector('legend')?.textContent || name))
    const radio = first.type === 'radio'
    out.push({
      info: { key: k, label, type: radio ? 'radio' : 'checkbox', required: inputs.some((i) => i.required) || requiredOf(first, label, adapter), options: inputs.map(optionLabel) },
      kind: radio ? 'radios' : 'checkboxes',
      els: inputs,
      mark: first.closest<HTMLElement>('li.application-question, [data-field-path], fieldset, [role=group]') ?? first,
    })
  }
  return out
}

// --- filling ----------------------------------------------------------------------------------------------

const unready = new Set<string>() // React dropdowns not wired up yet on the last pass
const touchedByMe = new WeakSet<Element>() // fields I typed in myself (trusted events): never overwritten
const filledByUs = new Map<string, string>() // key -> what we put there
// File fields get a file at most once per page. Sites remove a file with their own button, and some swap the
// input for a fresh empty one after an upload, so an empty file field doesn't mean "fill me": after the first
// attach (or my own upload) it's mine. Only "Fill again" in the side panel attaches again.
const fileDone = new Set<string>()
document.addEventListener('change', (e) => {
  const t = e.target
  if (e.isTrusted && t instanceof HTMLInputElement && t.type === 'file' && t.dataset.autopilotKey) fileDone.add(t.dataset.autopilotKey)
}, true)

document.addEventListener('input', (e) => { if (e.isTrusted && e.target instanceof Element) touchedByMe.add(e.target) }, true)
document.addEventListener('change', (e) => { if (e.isTrusted && e.target instanceof Element) touchedByMe.add(e.target) }, true)
// A dropdown button I opened myself is mine too.
document.addEventListener('click', (e) => {
  const b = e.isTrusted && e.target instanceof Element ? e.target.closest('button[aria-haspopup=listbox]') : null
  if (b) touchedByMe.add(b)
}, true)

// The one kind of button the extension may click: a Workday dropdown, to choose an option in it.
// Anything that could move, save or send the application is refused here, whatever the adapter found.
const NOT_A_DROPDOWN = /submit|next|continue|save|apply|back|sign.?in|create.?account|delete|remove|upload|add\b/i
function isDropdown(el: Element): el is HTMLButtonElement {
  return el.tagName === 'BUTTON' && el.getAttribute('aria-haspopup') === 'listbox' && (el as HTMLButtonElement).type !== 'submit'
    && !!el.closest(WD_FIELD) && !NOT_A_DROPDOWN.test(el.getAttribute('data-automation-id') ?? '')
    && !/pageFooter|bottom-navigation/i.test(el.closest('[data-automation-id]')?.getAttribute('data-automation-id') ?? '')
}
const PLACEHOLDER = /^(select one|select|choose one|--)?$/i
const press = (el: Element) => {
  for (const type of ['mousedown', 'mouseup', 'click']) el.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, button: 0 }))
}
const visibleOptions = (btn: Element) => {
  const id = btn.getAttribute('aria-controls')
  const scope = (id && document.getElementById(id)) || [...document.querySelectorAll('[role=listbox]')].filter((l) => l.getClientRects().length).pop()
  return scope ? [...scope.querySelectorAll<HTMLElement>('[role=option]')].filter((o) => o.getClientRects().length) : []
}

function setNative(el: HTMLInputElement | HTMLTextAreaElement, value: string) {
  const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype
  Object.getOwnPropertyDescriptor(proto, 'value')!.set!.call(el, value)
  el.dispatchEvent(new Event('input', { bubbles: true }))
  el.dispatchEvent(new Event('change', { bubbles: true }))
  el.dispatchEvent(new FocusEvent('blur'))
  el.dispatchEvent(new FocusEvent('focusout', { bubbles: true }))
}

function fileFrom(b64: string, name: string): File {
  const bin = atob(b64)
  const bytes = new Uint8Array(bin.length)
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i)
  return new File([bytes], name, { type: 'application/pdf' })
}

async function apply(f: Found, p: FieldPlan, roleId: string | null): Promise<FieldPlan> {
  if (f.els.some((e) => touchedByMe.has(e))) return { ...p, status: 'skip', note: 'You filled this yourself' }
  if (p.action === 'none') return p
  const el = f.els[0]
  try {
    switch (f.kind) {
      case 'input': {
        const input = el as HTMLInputElement
        if (p.value == null) return p
        if (input.value === p.value) break
        setNative(input, p.value)
        break
      }
      case 'native-select': {
        const sel = el as HTMLSelectElement
        const want = sameOption([...sel.options].map((o) => o.text.trim()), p.value ?? '')
        const opt = [...sel.options].find((o) => o.text.trim() === want)
        if (!opt) return { ...p, status: 'needs_input', note: `No option “${p.value}” here` }
        sel.value = opt.value
        sel.dispatchEvent(new Event('input', { bubbles: true }))
        sel.dispatchEvent(new Event('change', { bubbles: true }))
        break
      }
      case 'radios':
      case 'checkboxes': {
        const wanted = p.values ?? (p.value ? [p.value] : [])
        const inputs = f.els as HTMLInputElement[]
        const labels = inputs.map(optionLabel)
        let hit = 0
        inputs.forEach((i, n) => {
          const on = wanted.some((w) => sameOption([labels[n]], w))
          // Clicking the radio/checkbox input itself (a form control, never a button) is how React
          // forms register the choice; setting .checked alone gets undone on the next render.
          if (on && !i.checked) i.click()
          if (on) hit++
        })
        if (!hit) return { ...p, status: 'needs_input', note: `No option “${wanted.join(', ')}” here` }
        break
      }
      case 'pick': {
        // A Workday dropdown drawn as a button: open it, choose the matching option, and nothing else.
        // If it already shows a choice (mine, or Workday's from my resume) it's left alone.
        if (!p.value) return p
        const ask = { ...p, status: 'needs_input' as const, note: `Choose “${p.value}”` }
        if (!isDropdown(el)) return ask
        const shown = text(el)
        if (!PLACEHOLDER.test(shown)) return shown === p.value || sameOption([shown], p.match ?? p.value) ? { ...p, value: shown } : { ...p, status: 'skip', note: `Left as “${shown}”` }
        press(el)
        let options: HTMLElement[] = []
        for (let i = 0; i < 20 && !options.length; i++) {
          await sleep(150)
          options = visibleOptions(el)
        }
        const pick = pickOption(options.map((o) => text(o)), p.match ?? p.value)
        const option = options.find((o) => text(o) === pick)
        if (!option || option.querySelector('button, a, [type=submit]')) {
          el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
          return ask
        }
        press(option)
        for (let i = 0; i < 10 && PLACEHOLDER.test(text(el)); i++) await sleep(100)
        if (text(el) !== pick) return ask
        return { ...p, value: pick }
      }
      case 'yesno': {
        // Ashby draws Yes/No as two buttons over a hidden checkbox; the checkbox is the real input
        // (checked = Yes, unchecked after an answer = No), so the buttons are never clicked.
        const want = /^y/i.test(p.value ?? '') ? 'yes' : /^n/i.test(p.value ?? '') ? 'no' : null
        if (!want) return { ...p, status: 'needs_input' }
        const box = el.closest('.ashby-application-form-input-yesno')
        const pressed = (o: string) => box?.querySelector(`[data-option="${o}"]`)?.getAttribute('aria-pressed') === 'true'
        for (let i = 0; i < 3 && !pressed(want); i++) {
          ;(el as HTMLInputElement).click()
          await sleep(60)
        }
        if (!pressed(want)) return { ...p, status: 'needs_input', note: `Couldn't set “${p.value}”` }
        break
      }
      case 'autocomplete': {
        // A type-ahead the page fills from its own lookup: type the search, then choose the matching option.
        const input = el as HTMLInputElement
        let pick: string | null = null
        for (const term of p.search ?? [p.value ?? '']) {
          setNative(input, term)
          input.dispatchEvent(new FocusEvent('focus'))
          let options: HTMLElement[] = []
          for (let i = 0; i < 25 && !options.length; i++) {
            await sleep(200)
            const listId = input.getAttribute('aria-controls')
            const scope = (listId && document.getElementById(listId)) || document
            options = [...scope.querySelectorAll<HTMLElement>('[role=option]')]
          }
          pick = pickOption(options.map((o) => text(o)), p.match ?? p.value ?? '')
          const option = options.find((o) => text(o) === pick)
          if (option) {
            for (const type of ['mousedown', 'mouseup', 'click']) option.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, button: 0 }))
            break
          }
        }
        if (!pick) return { ...p, status: 'needs_input', note: `Pick “${p.value}” from the list yourself` }
        return { ...p, value: pick }
      }
      case 'react': {
        if (unready.has(f.info.key)) return { ...p, status: 'pending', note: 'Waiting for the page' }
        if (p.action === 'search') {
          let pick: string | null = null
          for (const term of p.search ?? [p.value ?? '']) {
            const found = await pageCall<{ options: string[] }>({ op: 'search', key: f.info.key, terms: [term] })
            pick = found ? pickOption(found.options, p.match ?? p.value ?? '') : null
            if (pick) break
          }
          if (!pick) return { ...p, status: 'needs_input', note: `Pick “${p.value}” from the list yourself` }
          await pageCall({ op: 'choose', key: f.info.key, label: pick })
          return { ...p, value: pick }
        }
        const labels = p.values ?? (p.value ? [p.value] : [])
        const cur = await pageCall<{ values: string[] }>({ op: 'current', key: f.info.key }, 3000)
        if (cur && labels.every((l) => cur.values.includes(l))) break
        const res = await pageCall<{ chosen: string[] }>({ op: 'select', key: f.info.key, labels })
        if (!res || !res.chosen?.length) return { ...p, status: 'needs_input', note: `Couldn't pick “${labels.join(', ')}”` }
        break
      }
      case 'file': {
        const input = el as HTMLInputElement
        if (!p.file) return p
        if (input.files?.length && filledByUs.get(f.info.key) === p.source) break
        if (fileDone.has(f.info.key)) return { ...p, status: 'skip', note: 'You removed or replaced this file, so it stays your choice' }
        const doc = await bg<{ name: string; b64: string }>({ type: 'file', kind: p.file, role_id: roleId })
        const dt = new DataTransfer()
        dt.items.add(fileFrom(doc.b64, doc.name))
        input.files = dt.files
        input.dispatchEvent(new Event('input', { bubbles: true }))
        input.dispatchEvent(new Event('change', { bubbles: true }))
        filledByUs.set(f.info.key, p.source ?? '')
        fileDone.add(f.info.key)
        // The file keeps a plain name for the recruiter; say which of my resumes it is.
        return { ...p, value: doc.name, note: p.file === 'resume' && p.value ? `${p.value} attached as “${doc.name}”` : p.note }
      }
    }
  } catch (e) {
    return { ...p, status: 'needs_input', note: `Couldn't fill: ${(e as Error).message}` }
  }
  filledByUs.set(f.info.key, p.value ?? '')
  return p
}

// --- marking what happened ---------------------------------------------------------------------------------

const STYLE = `
[data-autopilot-status="fill"] { outline: 2px solid #16a34a !important; outline-offset: 2px; }
[data-autopilot-status="review"] { outline: 2px solid #d97706 !important; outline-offset: 2px; }
[data-autopilot-status="needs_input"] { outline: 2px solid #dc2626 !important; outline-offset: 2px; }
[data-autopilot-status="pending"] { outline: 2px dashed #2563eb !important; outline-offset: 2px; }
`
function ensureStyle() {
  if (document.getElementById('autopilot-style')) return
  const s = document.createElement('style')
  s.id = 'autopilot-style'
  s.textContent = STYLE
  document.head.appendChild(s)
}

function mark(f: Found, p: FieldPlan) {
  if (p.status === 'skip') {
    delete f.mark.dataset.autopilotStatus
    return
  }
  f.mark.dataset.autopilotStatus = p.status
  f.mark.title = `Autopilot: ${p.status === 'fill' ? 'filled from your profile' : p.status === 'review' ? 'check this' : p.status === 'pending' ? 'drafting…' : 'needs you'}${p.note ? ` (${p.note})` : ''}`
}

let pill: HTMLElement | null = null
function showPill(message: string) {
  if (!pill) {
    const host = document.createElement('div')
    host.id = 'autopilot-pill'
    host.style.cssText = 'position:fixed;right:16px;bottom:16px;z-index:2147483647;pointer-events:none'
    const root = host.attachShadow({ mode: 'open' })
    pill = document.createElement('div')
    pill.style.cssText = 'font:13px/1.3 -apple-system,system-ui,sans-serif;background:#18181b;color:#fff;padding:8px 12px;border-radius:999px;box-shadow:0 4px 16px rgba(0,0,0,.25)'
    root.appendChild(pill)
    document.documentElement.appendChild(host)
  }
  pill.textContent = message
}

// --- the run ---------------------------------------------------------------------------------------------

interface State {
  roleId: string | null
  role: Plan['role']
  how: string | null
  candidates: { id: string; company: string; title: string }[]
  plan: FieldPlan[]
  prep_state: Plan['prep_state']
  prep_error?: string | null
  resume?: Plan['resume']
  drafts: Plan['drafts']
  summary: string
  error?: string
  submitted?: boolean
}

let found: Found[] = []
let running = false
let rerun = false
let state: State = { roleId: null, role: null, how: null, candidates: [], plan: [], prep_state: 'none', drafts: [], summary: '' }

async function publish() {
  try {
    await bg({ type: 'state', state: { ...state, url: location.href, frame: window === window.top ? 'top' : 'frame' } })
  } catch {
    /* side panel closed or worker asleep */
  }
}

let unreadyRetries = 0

async function fillOnce(adapter: Adapter, initialForm: HTMLElement) {
  if (running) {
    rerun = true
    return
  }
  running = true
  // Sites re-render: use the form that's on the page now.
  const form = adapter.form() ?? initialForm
  try {
    ensureStyle()
    found = await discover(form, adapter)
    const plan = await bg<Plan>({ type: 'plan', role_id: state.roleId, fields: found.map((f) => f.info) })
    const byKey = new Map(plan.fields.map((p) => [p.key, p]))
    const results: FieldPlan[] = []
    // The resume first: some systems read it and fill fields themselves, which the profile then corrects.
    const order = [...found].sort((a, b) => Number(b.kind === 'file') - Number(a.kind === 'file'))
    let attached = false
    for (const f of order) {
      const p = byKey.get(f.info.key)
      if (!p) continue
      if (f.kind !== 'file' && attached) {
        attached = false
        await sleep(adapter.afterResumeMs)
      }
      const r = await apply(f, p, state.roleId)
      if (f.kind === 'file' && r.file === 'resume' && r.status !== 'needs_input') attached = true
      mark(f, r)
      results.push(r)
    }
    state = { ...state, role: plan.role, plan: results, prep_state: plan.prep_state, prep_error: plan.prep_error, resume: plan.resume, drafts: plan.drafts, summary: summary(results), error: undefined }
    const sent = results.find((r) => r.file === 'resume' && r.status !== 'needs_input' && r.status !== 'skip')
    showPill(`Autopilot: ${state.summary}${sent && plan.resume?.label ? ` · ${plan.resume.label} attached` : ''}. Review, then submit yourself.`)
    // Dropdowns the page hadn't wired up yet (busy pages): try those again shortly.
    if (unready.size && unreadyRetries++ < 5) setTimeout(() => void fillOnce(adapter, form), 1500)
  } catch (e) {
    state = { ...state, error: (e as Error).message }
    showPill(`Autopilot: ${(e as Error).message}`)
  } finally {
    running = false
    await publish()
    if (rerun) {
      rerun = false
      void fillOnce(adapter, form)
    }
  }
}

function snapshotValues(): Promise<{ key: string; label: string; value: string; source?: string | null }[]> {
  return Promise.all(
    found.map(async (f) => {
      const el = f.els[0] as HTMLInputElement
      let value = ''
      if (f.kind === 'input' || f.kind === 'native-select') value = f.kind === 'native-select' ? text((el as unknown as HTMLSelectElement).selectedOptions[0]) : el.value
      else if (f.kind === 'radios' || f.kind === 'checkboxes') value = (f.els as HTMLInputElement[]).filter((i) => i.checked).map(optionLabel).join(', ')
      else if (f.kind === 'file') value = [...(el.files ?? [])].map((x) => x.name).join(', ')
      else if (f.kind === 'react') value = ((await pageCall<{ values: string[] }>({ op: 'current', key: f.info.key }, 2000))?.values ?? []).join(', ')
      const planned = state.plan.find((p) => p.key === f.info.key)
      return { key: f.info.key, label: f.info.label, value, source: planned && planned.value === value ? planned.source : 'typed' }
    }),
  )
}

function watchSubmit(form: HTMLElement) {
  // Passive: record what's on the form when I submit. Never prevents or triggers anything.
  const record = () => {
    submitAt = Date.now()
    void snapshotValues().then((values) => bg({ type: 'snapshot', role_id: state.roleId, values }).catch(() => {}))
  }
  form.addEventListener('submit', record, true)
  document.addEventListener(
    'click',
    (e) => {
      const t = (e.target as Element | null)?.closest('button, input[type=submit], a')
      if (!e.isTrusted || !t) return
      const label = (t.textContent || (t as HTMLInputElement).value || '').trim()
      if ((t as HTMLButtonElement).type === 'submit' || /^submit/i.test(label) || t.id === 'btn-submit') record()
    },
    true,
  )
}

// When I last clicked Submit: some systems (Ashby) swap in their thank-you message without a new page.
let submitAt = 0

async function checkSubmitted(adapter: Adapter): Promise<boolean> {
  const f = adapter.form()
  const formPresent = !!f && f.getClientRects().length > 0 // a hidden form counts as gone
  if (!looksSubmitted(location.href, document.body?.innerText ?? '', formPresent)) return false
  try {
    const res = await bg<{ logged: boolean; company?: string; role?: State['role']; session?: { left: number } | null }>({ type: 'submitted', url: location.href })
    if (res.logged) {
      // A confirmation page is a fresh page: it takes the role that was just logged.
      state = { ...state, submitted: true, roleId: res.role?.id ?? state.roleId, role: res.role ?? state.role }
      const next = res.session ? ` · Next role in the side panel (${res.session.left} left)` : ''
      showPill(`Autopilot: logged your application${res.company ? ` to ${res.company}` : ''} ✓${next}`)
      await publish()
    }
  } catch {
    /* not paired */
  }
  return true
}

// The site says I applied before: log it so the app stops offering this role. Only for a role matched by its
// own link (or the session's current role), never a guess.
let alreadyLogged = false
async function checkAlreadyApplied(): Promise<void> {
  if (alreadyLogged || !state.roleId || !['id', 'url', 'session'].includes(state.how ?? '')) return
  if (!saysAlreadyApplied(document.body?.innerText ?? '')) return
  alreadyLogged = true
  try {
    const res = await bg<{ company?: string; session?: { left: number } | null }>({ type: 'already-applied', role_id: state.roleId, url: location.href })
    state = { ...state, submitted: true }
    const next = res.session ? ` · Next role in the side panel (${res.session.left} left)` : ''
    showPill(`Autopilot: this site says you already applied${res.company ? ` to ${res.company}` : ''}, so it's logged as Applied ✓${next}`)
    await publish()
  } catch {
    alreadyLogged = false
  }
}

async function main() {
  const adapter = adapterFor(location.hostname)
  if (await checkSubmitted(adapter)) return
  if (adapter.accountPage?.()) {
    // Signing in and creating accounts are mine: nothing is filled here, not even the email.
    state = { ...state, error: 'Sign in or create your account yourself. Each page of the application fills in as it opens after that.' }
    showPill('Autopilot: sign in or create your account yourself; I fill the application pages after that')
    await publish()
  }
  // Some systems show the form only after I click their Apply button: wait for it as long as the page is open.
  const form = adapter.form() ?? (await new Promise<HTMLElement>((resolve) => {
    const obs = new MutationObserver(() => {
      const f = adapter.form()
      if (f) {
        obs.disconnect()
        resolve(f)
      }
    })
    obs.observe(document.documentElement, { childList: true, subtree: true })
  }))
  // Server-rendered forms (Greenhouse) only work once React has attached to them.
  for (let i = 0; i < 40; i++) {
    const r = await pageCall<{ ready: boolean }>({ op: 'hydrated' }, 1000)
    if (r?.ready) break
    await sleep(250)
  }
  try {
    const m = await bg<{ role: State['role']; how: string | null; candidates: State['candidates'] }>({ type: 'match', url: location.href })
    state = { ...state, roleId: m.role?.id ?? null, role: m.role, how: m.how, candidates: m.candidates, error: undefined }
    // Past the sign-in: remember this Workday site (its name only) for the app's list of my accounts.
    if (adapter === workday) void bg({ type: 'workday-account', url: location.href, company: m.role?.company ?? null }).catch(() => {})
  } catch (e) {
    state = { ...state, error: (e as Error).message }
    showPill(`Autopilot: ${(e as Error).message}`)
    await publish()
    return
  }
  await checkAlreadyApplied()
  await fillOnce(adapter, form)
  watchSubmit(form)

  // Fields that appear later (conditional questions, the next step of a multi-page form, even when the
  // site swaps the whole form out) and drafts that finish later get filled too.
  let timer: number | undefined
  let current: HTMLElement = form
  const countOf = (f: HTMLElement) => f.querySelectorAll('input, textarea, select, button[aria-haspopup=listbox]').length
  let countControls = countOf(form)
  new MutationObserver(() => {
    clearTimeout(timer)
    timer = window.setTimeout(() => {
      const now = adapter.form()
      if (!now) return
      const fresh = countOf(now)
      if (now !== current || fresh !== countControls) {
        current = now
        countControls = fresh
        void fillOnce(adapter, now)
      }
    }, 800)
  }).observe(document.documentElement, { childList: true, subtree: true })
  const poll = window.setInterval(() => {
    if (state.prep_state === 'running' || state.plan.some((p) => p.status === 'pending')) void fillOnce(adapter, form!)
    else clearInterval(poll)
  }, 5000)
  // Single-page confirmation (Greenhouse shows it without a reload).
  let lastUrl = location.href
  const watchUrl = window.setInterval(async () => {
    void checkAlreadyApplied()
    if (location.href !== lastUrl || !document.contains(current) || Date.now() - submitAt < 120_000) {
      lastUrl = location.href
      if (await checkSubmitted(adapter)) clearInterval(watchUrl)
    }
  }, 1000)

  chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
    if (msg.type === 'refill') {
      if (msg.role_id !== undefined) state = { ...state, roleId: msg.role_id }
      fileDone.clear() // I asked for it: files are attached again (e.g. after choosing another resume)
      void fillOnce(adapter, form!).then(() => reply({ ok: true }))
      return true
    }
    if (msg.type === 'reveal') {
      const f = found.find((x) => x.info.key === msg.key)
      f?.mark.scrollIntoView({ block: 'center', behavior: 'smooth' })
      ;(f?.els[0] as HTMLElement | undefined)?.focus?.()
      reply({ ok: !!f })
    }
    return false
  })
}

function capturePage(): Promise<{ saved: string }> {
  // A copy of this page's form for building fill rules, with every value I typed or that was filled removed.
  // Some forms (SmartRecruiters, for one) are built from web components whose fields live in shadow roots,
  // which a plain copy leaves out, so those are written into the copy too.
  const roots: ShadowRoot[] = []
  const walk = (n: Document | ShadowRoot) =>
    n.querySelectorAll('*').forEach((e) => {
      if (e.shadowRoot) {
        roots.push(e.shadowRoot)
        walk(e.shadowRoot)
      }
    })
  walk(document)
  const fields = (n: Document | ShadowRoot) => n.querySelectorAll('input, textarea, select').length
  const shadowFields = roots.reduce((a, r) => a + fields(r), 0)
  let html = (document.documentElement as HTMLElement & { getHTML(o: object): string }).getHTML({ serializableShadowRoots: true, shadowRoots: roots })
  html = html
    .replace(/<(script|style|noscript|svg)\b[\s\S]*?<\/\1>/gi, '')
    .replace(/<(img|link|iframe)\b[^>]*>/gi, '')
    .replace(/\s(value|data-autopilot-status)="[^"]*"/gi, '')
    .replace(/\stitle="Autopilot:[^"]*"/g, '')
    .replace(/(<textarea\b[^>]*>)[\s\S]*?(<\/textarea>)/gi, '$1$2')
    .replace(/<div id="autopilot-pill"[\s\S]*?<\/div>/, '')
  const note = `<!-- autopilot capture: ${fields(document)} fields in the page, ${shadowFields} in ${roots.length} shadow roots, ` +
    `${document.querySelectorAll('iframe').length} iframes (${[...document.querySelectorAll('iframe')].map((f) => f.src.split('?')[0]).join(' ')}) -->`
  return bg<{ saved: string }>({ type: 'capture', url: location.href, html: `<!doctype html>${note}\n<html>${html}</html>` })
}

// Injected once per frame, whether by the manifest or by "Fill this page".
const w = window as unknown as { __autopilotFill?: boolean }
if (!w.__autopilotFill) {
  w.__autopilotFill = true
  // "Save this form" works on any page, including ones where no form was recognized (the top frame answers).
  chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
    if (msg.type !== 'capture' || window !== window.top) return false
    capturePage().then(reply, (e) => reply({ error: String(e) }))
    return true
  })
  void main()
}
