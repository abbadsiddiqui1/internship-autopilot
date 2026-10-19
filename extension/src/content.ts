// The fill engine (SPEC §15.4). Finds the fields on an application form, asks the app what goes in
// each, fills them the way typing or picking would, and marks what it did. It has no code that clicks
// buttons: Submit, Next and everything else stay with me. It never overwrites a field I typed in.
import {
  cleanLabel,
  type FieldInfo,
  type FieldPlan,
  type FieldType,
  looksSubmitted,
  NEVER,
  type Plan,
  pickOption,
  sameOption,
  summary,
} from './core'

type Kind = 'input' | 'react' | 'native-select' | 'radios' | 'checkboxes' | 'file'
interface Found {
  info: FieldInfo
  kind: Kind
  els: HTMLElement[]
  mark: HTMLElement
}
interface Adapter {
  name: string
  form(): HTMLElement | null
  /** The question text for a field, from the system's own markup. */
  questionLabel(el: HTMLElement): string | null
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

function adapterFor(host: string): Adapter | null {
  if (/(^|\.)greenhouse\.io$/.test(host)) return greenhouse
  if (/(^|\.)lever\.co$/.test(host)) return lever
  return null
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

const keyOf = (el: HTMLElement) => el.getAttribute('name') || el.id || ''
let autoKey = 0
function tag(el: HTMLElement, key: string) {
  if (!el.dataset.autopilotKey) el.dataset.autopilotKey = key || `field-${++autoKey}`
  return el.dataset.autopilotKey
}

function labelFor(el: HTMLElement, adapter: Adapter): string {
  const byIds = el.getAttribute('aria-labelledby')
  if (byIds) {
    const t = byIds.split(/\s+/).map((id) => text(document.getElementById(id))).join(' ')
    if (t) return t
  }
  const aria = el.getAttribute('aria-label')
  if (aria && !/^attach$/i.test(aria)) return aria
  const q = adapter.questionLabel(el)
  if (q) return q
  if (el.id) {
    const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`)
    if (l && !/^attach$/i.test(text(l))) return text(l)
  }
  const wrap = el.closest('label')
  if (wrap) return text(wrap)
  return el.getAttribute('placeholder') || keyOf(el)
}

function requiredOf(el: HTMLElement, label: string): boolean {
  if ((el as HTMLInputElement).required || el.getAttribute('aria-required') === 'true') return true
  const group = el.closest('[aria-required]')
  if (group?.getAttribute('aria-required') === 'true') return true
  const li = el.closest('li.application-question')
  return !!li?.querySelector('.application-label .required') || /[*✱]\s*$/.test(label)
}

function visibleBox(el: HTMLElement): HTMLElement {
  return (
    el.closest<HTMLElement>('.select__control, .select-shell') ??
    el.closest<HTMLElement>('.file-upload, li.application-question, .field-wrapper') ??
    el
  )
}

async function discover(form: HTMLElement, adapter: Adapter): Promise<Found[]> {
  const out: Found[] = []
  const groups = new Map<string, HTMLInputElement[]>()
  const controls = form.querySelectorAll<HTMLElement>('input, textarea, select')
  for (const el of controls) {
    const input = el as HTMLInputElement
    const type = (input.type || el.tagName).toLowerCase()
    const key = keyOf(el)
    if (['hidden', 'submit', 'button', 'image', 'reset', 'password', 'search'].includes(type)) continue
    if (NEVER.test(key) || NEVER.test(el.className) || el.closest('.iti__dropdown-content, .iti__country-list')) continue
    if (el.getAttribute('aria-hidden') === 'true' && type !== 'file') continue
    if (/requiredInput/.test(el.className)) continue
    if (type === 'radio' || type === 'checkbox') {
      const list = groups.get(input.name || key) ?? []
      list.push(input)
      groups.set(input.name || key, list)
      continue
    }
    const label = cleanLabel(labelFor(el, adapter))
    const k = tag(el, key)
    if (el.getAttribute('role') === 'combobox') {
      const meta = await pageCall<{ found: boolean; multi: boolean; async: boolean; options: string[] }>({ op: 'options', key: k }, 3000)
      const t: FieldType = !meta?.found ? 'select' : meta.async ? 'search' : meta.multi ? 'multi_select' : 'select'
      // A dropdown React hasn't wired up yet is never typed into; the next pass picks it up.
      out.push({ info: { key: k, label, type: t, required: requiredOf(el, label), options: meta?.found && !meta.async ? meta.options : [] }, kind: 'react', els: [el], mark: visibleBox(el) })
      continue
    }
    if (type === 'file') {
      out.push({ info: { key: k, label, type: 'file', required: requiredOf(el, label) }, kind: 'file', els: [el], mark: visibleBox(el) })
    } else if (el.tagName === 'SELECT') {
      const sel = el as HTMLSelectElement
      const options = [...sel.options].filter((o) => o.value !== '').map((o) => o.text.trim())
      out.push({ info: { key: k, label, type: sel.multiple ? 'multi_select' : 'select', required: requiredOf(el, label), options }, kind: 'native-select', els: [el], mark: el })
    } else {
      out.push({ info: { key: k, label, type: el.tagName === 'TEXTAREA' ? 'textarea' : 'text', required: requiredOf(el, label) }, kind: 'input', els: [el], mark: el })
    }
  }
  for (const [name, inputs] of groups) {
    const first = inputs[0]
    const k = tag(first, name)
    inputs.forEach((i) => (i.dataset.autopilotKey = k))
    const label = cleanLabel(adapter.questionLabel(first) ?? (first.closest('fieldset')?.querySelector('legend')?.textContent || name))
    const options = inputs.map((i) => text(i.closest('label')) || i.value)
    const radio = first.type === 'radio'
    out.push({
      info: { key: k, label, type: radio ? 'radio' : 'checkbox', required: inputs.some((i) => i.required) || requiredOf(first, label), options },
      kind: radio ? 'radios' : 'checkboxes',
      els: inputs,
      mark: (first.closest<HTMLElement>('li.application-question, fieldset, [role=group]') ?? first),
    })
  }
  return out
}

// --- filling ----------------------------------------------------------------------------------------------

const touchedByMe = new WeakSet<Element>() // fields I typed in myself (trusted events): never overwritten
const filledByUs = new Map<string, string>() // key -> what we put there

document.addEventListener('input', (e) => { if (e.isTrusted && e.target instanceof Element) touchedByMe.add(e.target) }, true)
document.addEventListener('change', (e) => { if (e.isTrusted && e.target instanceof Element) touchedByMe.add(e.target) }, true)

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
        const labels = inputs.map((i) => text(i.closest('label')) || i.value)
        let hit = 0
        inputs.forEach((i, n) => {
          const on = wanted.some((w) => sameOption([labels[n]], w))
          if (on && !i.checked) {
            i.checked = true
            i.dispatchEvent(new Event('input', { bubbles: true }))
            i.dispatchEvent(new Event('change', { bubbles: true }))
          }
          if (on) hit++
        })
        if (!hit) return { ...p, status: 'needs_input', note: `No option “${wanted.join(', ')}” here` }
        break
      }
      case 'react': {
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
        const doc = await bg<{ name: string; b64: string }>({ type: 'file', kind: p.file, role_id: roleId })
        const dt = new DataTransfer()
        dt.items.add(fileFrom(doc.b64, doc.name))
        input.files = dt.files
        input.dispatchEvent(new Event('input', { bubbles: true }))
        input.dispatchEvent(new Event('change', { bubbles: true }))
        filledByUs.set(f.info.key, p.source ?? '')
        return { ...p, value: doc.name }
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

async function fillOnce(adapter: Adapter, form: HTMLElement) {
  if (running) {
    rerun = true
    return
  }
  running = true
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
    showPill(`Autopilot: ${state.summary}. Review, then submit yourself.`)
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
      else if (f.kind === 'radios' || f.kind === 'checkboxes') value = (f.els as HTMLInputElement[]).filter((i) => i.checked).map((i) => text(i.closest('label')) || i.value).join(', ')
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

async function checkSubmitted(adapter: Adapter | null): Promise<boolean> {
  const formPresent = !!adapter?.form()
  if (!looksSubmitted(location.href, document.body?.innerText ?? '', formPresent)) return false
  try {
    const res = await bg<{ logged: boolean; company?: string }>({ type: 'submitted', url: location.href })
    if (res.logged) {
      state = { ...state, submitted: true }
      showPill(`Autopilot: logged your application${res.company ? ` to ${res.company}` : ''} ✓`)
      await publish()
    }
  } catch {
    /* not paired */
  }
  return true
}

async function main() {
  const adapter = adapterFor(location.hostname)
  if (!adapter) return
  if (await checkSubmitted(adapter)) return
  let form: HTMLElement | null = null
  for (let i = 0; i < 60 && !form; i++) {
    form = adapter.form()
    if (!form) await sleep(500)
  }
  if (!form) return
  // Server-rendered forms (Greenhouse) only work once React has attached to them.
  for (let i = 0; i < 40; i++) {
    const r = await pageCall<{ ready: boolean }>({ op: 'hydrated' }, 1000)
    if (r?.ready) break
    await sleep(250)
  }
  try {
    const m = await bg<{ role: State['role']; how: string | null; candidates: State['candidates'] }>({ type: 'match', url: location.href })
    state = { ...state, roleId: m.role?.id ?? null, role: m.role, how: m.how, candidates: m.candidates }
  } catch (e) {
    state = { ...state, error: (e as Error).message }
    showPill(`Autopilot: ${(e as Error).message}`)
    await publish()
    return
  }
  await fillOnce(adapter, form)
  watchSubmit(form)

  // Fields that appear later (conditional questions) and drafts that finish later get filled too.
  let timer: number | undefined
  new MutationObserver(() => {
    clearTimeout(timer)
    timer = window.setTimeout(() => {
      const fresh = form!.querySelectorAll('input, textarea, select').length
      if (fresh !== countControls) {
        countControls = fresh
        void fillOnce(adapter, form!)
      }
    }, 800)
  }).observe(form, { childList: true, subtree: true })
  let countControls = form.querySelectorAll('input, textarea, select').length
  const poll = window.setInterval(() => {
    if (state.prep_state === 'running' || state.plan.some((p) => p.status === 'pending')) void fillOnce(adapter, form!)
    else clearInterval(poll)
  }, 5000)
  // Single-page confirmation (Greenhouse shows it without a reload).
  let lastUrl = location.href
  const watchUrl = window.setInterval(async () => {
    if (location.href !== lastUrl || !document.contains(form!)) {
      lastUrl = location.href
      if (await checkSubmitted(adapter)) clearInterval(watchUrl)
    }
  }, 1000)

  chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
    if (msg.type === 'refill') {
      if (msg.role_id !== undefined) state = { ...state, roleId: msg.role_id }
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

void main()
