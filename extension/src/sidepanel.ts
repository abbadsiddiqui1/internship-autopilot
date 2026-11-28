// Side panel: what the extension did on the current tab, the fields that need me, the drafts to review,
// and which role this page is. Reads the per-tab state the content script publishes.
import type { FieldPlan, Plan } from './core'

interface TabState {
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
  url: string
}

const root = document.getElementById('root')!
let tabId: number | null = null

const esc = (s: unknown) => String(s ?? '').replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`)

async function activeTab(): Promise<number | null> {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true })
  return tab?.id ?? null
}

async function render() {
  tabId = await activeTab()
  const status = await chrome.runtime.sendMessage({ type: 'status' })
  if (!status.paired) {
    root.innerHTML = `<h1>Autopilot Fill</h1><p class="warn">${esc(status.error ?? 'Not paired with the app yet.')}</p>
      <p><a href="setup.html" target="_blank">Open setup</a></p>`
    return
  }
  const st = tabId == null ? undefined : ((await chrome.storage.session.get(`tab:${tabId}`))[`tab:${tabId}`] as TabState | undefined)
  if (!st) {
    root.innerHTML = `<h1>Autopilot Fill</h1><p class="muted">Press Apply in the app. On Greenhouse, Lever, Ashby, Workable, JazzHR and the other
      Easy apply systems, fields fill in as the form appears. On any other application page, use Fill this page.</p>
      <div class="row"><button id="fill-page">Fill this page</button><button id="open-app">Open the app</button>
      <button id="capture" title="Saves this page, without any values, to logs/captures/ on this Mac so fill rules can be built for it">Save this form</button></div>
      <p id="fill-note" class="small muted"></p><p id="capture-note" class="small muted"></p>`
    document.getElementById('open-app')!.onclick = () => chrome.runtime.sendMessage({ type: 'open-app' })
    document.getElementById('capture')!.onclick = capture
    document.getElementById('fill-page')!.onclick = fillThisPage
    return
  }
  const session = (await chrome.runtime.sendMessage({ type: 'session' }))?.session as
    | { id: number; position: number; total: number; left: number; current: { id: string; company: string } | null }
    | null
    | undefined
  const inSession = session?.current && session.current.id === st.roleId ? session : null
  const need = st.plan.filter((p) => p.status === 'needs_input')
  const review = st.plan.filter((p) => p.status === 'review')
  const pending = st.plan.filter((p) => p.status === 'pending')
  const role = st.role ? `${esc(st.role.company)} · ${esc(st.role.title)}` : 'Not matched to a role in the app'
  const others = st.candidates.filter((c) => c.id !== st.roleId)
  root.innerHTML = `
    <h1>${role}</h1>
    ${st.how === 'recent' ? `<p class="small muted">Matched to the role you opened most recently.</p>` : ''}
    ${others.length ? `<div class="row small"><label>Wrong role? <select id="role"><option value="">Choose…</option>${others.map((c) => `<option value="${esc(c.id)}">${esc(c.company)} · ${esc(c.title)}</option>`).join('')}</select></label></div>` : ''}
    ${st.submitted ? `<p class="banner">Logged as Applied in the app ✓</p>` : ''}
    ${inSession ? `<div class="session"><p class="small"><strong>Apply session</strong> ${inSession.position + 1} of ${inSession.total} · ${inSession.left} left</p>
      <div class="row">${st.submitted
        ? `<button id="next-role" class="primary">${inSession.left ? `Next role (${inSession.left} left)` : 'Finish session'}</button>`
        : `<button id="applied-role" class="primary" title="Use this if you submitted but the confirmation wasn't recognized: logs it as Applied">I submitted it · next</button><button id="skip-role">Skip this role</button>`}<button id="stop-session">Stop session</button></div></div>` : ''}
    ${st.error ? `<p class="warn">${esc(st.error)}</p>` : ''}
    <p><strong>${esc(st.summary)}</strong>${st.resume?.path ? `<br><span class="small muted" title="${esc(st.resume.reason ?? '')}">Resume: ${esc(st.resume.label)}${st.resume.reason ? ` · ${esc(st.resume.reason)}` : ''}</span>` : ''}</p>
    <p class="small muted">Nothing is submitted for you. Review every field, then click the form's own Submit.</p>
    ${st.prep_state === 'running' ? `<p class="small muted">Drafting answers in the app…</p>` : ''}
    ${st.prep_error ? `<p class="warn small">Prep failed: ${esc(st.prep_error)}</p>` : ''}
    <div class="row"><button id="refill">Fill again</button><button id="open-app">Open the app</button><button id="capture" title="Saves this page's form, without any values, to logs/captures/ on this Mac so fill rules can be built for it">Save this form</button></div>
    <p id="capture-note" class="small muted"></p>
    ${section('Needs you', need)}
    ${section('Check these', review, true)}
    ${section('Drafting', pending)}
    ${drafts(st)}
  `
  const sessionAct = async (type: string, skip = false, applied = false) => {
    if (!inSession) return
    const res = await chrome.runtime.sendMessage({ type, id: inSession.id, skip, applied, tabId, role_id: st.roleId })
    if (res?.error) root.insertAdjacentHTML('afterbegin', `<p class="warn">${esc(res.error)}</p>`)
    void render()
  }
  document.getElementById('next-role')?.addEventListener('click', () => sessionAct('session-next'))
  document.getElementById('skip-role')?.addEventListener('click', () => sessionAct('session-next', true))
  document.getElementById('applied-role')?.addEventListener('click', () => sessionAct('session-next', false, true))
  document.getElementById('stop-session')?.addEventListener('click', () => sessionAct('session-stop'))
  document.getElementById('capture')!.onclick = capture
  document.getElementById('refill')!.onclick = () => tabId != null && chrome.tabs.sendMessage(tabId, { type: 'refill' })
  document.getElementById('open-app')!.onclick = () => chrome.runtime.sendMessage({ type: 'open-app' })
  document.getElementById('role')?.addEventListener('change', (e) => {
    const id = (e.target as HTMLSelectElement).value
    if (id && tabId != null) chrome.tabs.sendMessage(tabId, { type: 'refill', role_id: id })
  })
  root.querySelectorAll<HTMLElement>('[data-key]').forEach((el) => {
    el.onclick = () => tabId != null && chrome.tabs.sendMessage(tabId, { type: 'reveal', key: el.dataset.key })
  })
  root.querySelectorAll<HTMLButtonElement>('[data-copy]').forEach((b) => {
    b.onclick = () => navigator.clipboard.writeText(b.dataset.copy ?? '').then(() => (b.textContent = 'Copied'))
  })
}

async function capture() {
  const note = document.getElementById('capture-note')!
  try {
    const res = tabId == null ? null : await chrome.tabs.sendMessage(tabId, { type: 'capture' })
    note.textContent = res?.saved ? `Saved ${res.saved}` : res?.error ?? 'Nothing to save on this page'
  } catch {
    note.textContent = 'This page isn’t one the extension runs on. Press Fill this page first, then Save this form.'
  }
}

async function fillThisPage() {
  const note = document.getElementById('fill-note')!
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true })
  if (!tab?.id || !tab.url?.startsWith('https://')) {
    note.textContent = 'Open an application page first.'
    return
  }
  const origin = `${new URL(tab.url).origin}/*`
  // Chrome asks me once per site; nothing runs on a site I haven't allowed.
  const granted = await chrome.permissions.request({ origins: [origin] })
  if (!granted) {
    note.textContent = 'Not allowed on this site.'
    return
  }
  const res = await chrome.runtime.sendMessage({ type: 'fill-page', tabId: tab.id })
  note.textContent = res?.error ? res.error : 'Filling…'
}

function section(title: string, items: FieldPlan[], showValue = false) {
  if (!items.length) return ''
  return `<h2>${title} (${items.length})</h2><ul>${items
    .map(
      (p) => `<li><span class="dot ${p.status}"></span><a href="#" data-key="${esc(p.key)}">${esc(p.label)}</a>${p.eligibility ? ' <span class="small muted">eligibility</span>' : ''}
        ${p.note ? `<div class="small muted">${esc(p.note)}</div>` : ''}
        ${showValue && p.value ? `<div class="draft small">${esc(p.value)}</div>` : ''}
        ${p.draft ? `<div class="draft small">${esc(p.draft)}</div>` : ''}</li>`,
    )
    .join('')}</ul>`
}

function drafts(st: TabState) {
  const skipped = st.plan.filter((p) => p.status === 'skip' && p.draft)
  if (!skipped.length) return ''
  return `<h2>Drafts for optional questions</h2><ul>${skipped
    .map((p) => `<li>${esc(p.label)}<div class="draft small">${esc(p.draft)}</div><button data-copy="${esc(p.draft)}">Copy</button></li>`)
    .join('')}</ul>`
}

chrome.storage.session.onChanged.addListener((changes) => {
  if (tabId != null && changes[`tab:${tabId}`]) void render()
})
chrome.tabs.onActivated.addListener(() => void render())
chrome.tabs.onUpdated.addListener((id, info) => {
  if (id === tabId && info.status === 'complete') void render()
})
void render()
