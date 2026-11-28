// The service worker: the only part of the extension that talks to the app (http://127.0.0.1:8765 by
// default). Content scripts and the side panel send it messages; it adds the paired token.

const DEFAULT_APP = 'http://127.0.0.1:8765'
const SNAPSHOT_MINUTES = 15

interface Settings {
  app: string
  token: string | null
}

async function settings(): Promise<Settings> {
  const s = await chrome.storage.local.get(['app', 'token'])
  return { app: (s.app as string) || DEFAULT_APP, token: (s.token as string) || null }
}

async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const { app, token } = await settings()
  if (!token) throw new Error('Not paired: open the extension setup page and enter the code from the app')
  const res = await fetch(app + path, {
    ...init,
    headers: { 'Content-Type': 'application/json', 'x-autopilot-token': token, ...(init.headers ?? {}) },
  })
  if (res.status === 401) throw new Error('The app no longer recognizes this extension: pair it again')
  if (!res.ok) throw new Error(`${res.status}: ${(await res.json().catch(() => ({}))).detail ?? res.statusText}`)
  return (res.headers.get('content-type') ?? '').includes('json') ? res.json() : (res as unknown as T)
}

async function pair(app: string, code: string) {
  const res = await fetch(`${app}/api/ext/pair`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ code }),
  })
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail ?? `Pairing failed (${res.status})`)
  const { token } = await res.json()
  await chrome.storage.local.set({ app, token })
  return { ok: true }
}

async function fileB64(kind: string, roleId: string | null) {
  const { app, token } = await settings()
  const q = roleId ? `?role_id=${encodeURIComponent(roleId)}` : ''
  const res = await fetch(`${app}/api/ext/file/${kind}${q}`, { headers: { 'x-autopilot-token': token ?? '' } })
  if (!res.ok) throw new Error(`No ${kind} (${res.status})`)
  const name = decodeURIComponent((res.headers.get('content-disposition') ?? '').match(/filename\*=utf-8''([^;]+)/i)?.[1] ?? `${kind}.pdf`)
  const bytes = new Uint8Array(await res.arrayBuffer())
  let bin = ''
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  return { name, b64: btoa(bin) }
}

const tabKey = (tabId: number) => `tab:${tabId}`
const snapKey = (tabId: number) => `snap:${tabId}`

/** I clicked Submit on this tab (a fresh snapshot exists) but no confirmation page was recognized: log it anyway,
 *  with what I sent, so a role I applied to never comes back. Returns whether it logged one. */
async function logClickedSubmit(tabId: number, roleId?: string | null): Promise<boolean> {
  const snap = (await chrome.storage.session.get(snapKey(tabId)))[snapKey(tabId)] as
    | { role_id: string | null; values: unknown[]; at: number }
    | undefined
  if (!snap?.role_id || Date.now() - snap.at > SNAPSHOT_MINUTES * 60_000) return false
  if (roleId && snap.role_id !== roleId) return false
  await api('/api/ext/submitted', {
    method: 'POST',
    body: JSON.stringify({ role_id: snap.role_id, values: snap.values, url: '(you clicked Submit; no confirmation page was recognized)' }),
  })
  await chrome.storage.session.remove(snapKey(tabId))
  return true
}

async function handle(msg: Record<string, any>, sender: chrome.runtime.MessageSender): Promise<unknown> {
  const tabId = sender.tab?.id ?? msg.tabId
  switch (msg.type) {
    case 'pair':
      return pair(msg.app || DEFAULT_APP, msg.code)
    case 'status': {
      const s = await settings()
      if (!s.token) return { paired: false, app: s.app }
      try {
        await api('/api/ext/status')
        return { paired: true, app: s.app }
      } catch (e) {
        return { paired: false, app: s.app, error: (e as Error).message }
      }
    }
    case 'match':
      return api(`/api/ext/match?url=${encodeURIComponent(msg.url)}`)
    case 'plan':
      return api('/api/ext/plan', { method: 'POST', body: JSON.stringify({ role_id: msg.role_id, fields: msg.fields }) })
    case 'file':
      return fileB64(msg.kind, msg.role_id)
    case 'state': {
      // A page can have several frames running the filler; the tab shows the one with the real form
      // (the most fields it could fill), and that frame's later updates.
      if (tabId == null) return { ok: true }
      const frameId = sender.frameId ?? 0
      const useful = (st: any) => (st?.plan ?? []).filter((p: any) => p.status !== 'skip').length
      const cur = (await chrome.storage.session.get(tabKey(tabId)))[tabKey(tabId)] as any
      const keep = cur && cur.frameId !== frameId && !msg.state.submitted && useful(cur) > useful(msg.state)
      if (!keep && (msg.state.plan?.length || msg.state.error || msg.state.submitted || msg.state.frame === 'top'))
        await chrome.storage.session.set({ [tabKey(tabId)]: { ...msg.state, frameId, at: Date.now() } })
      return { ok: true }
    }
    case 'snapshot':
      if (tabId != null) await chrome.storage.session.set({ [snapKey(tabId)]: { role_id: msg.role_id, values: msg.values, at: Date.now() } })
      return { ok: true }
    case 'submitted': {
      // Only after I clicked Submit on this tab: visiting a "thanks" page alone logs nothing.
      if (tabId == null) return { logged: false }
      const snap = (await chrome.storage.session.get(snapKey(tabId)))[snapKey(tabId)] as
        | { role_id: string | null; values: unknown[]; at: number }
        | undefined
      if (!snap || !snap.role_id || Date.now() - snap.at > SNAPSHOT_MINUTES * 60_000) return { logged: false }
      const app = await api<{ company: string; title: string; session: unknown }>('/api/ext/submitted', {
        method: 'POST',
        body: JSON.stringify({ role_id: snap.role_id, values: snap.values, url: msg.url }),
      })
      await chrome.storage.session.remove(snapKey(tabId))
      const cur = (await chrome.storage.session.get(tabKey(tabId)))[tabKey(tabId)] ?? {}
      await chrome.storage.session.set({ [tabKey(tabId)]: { ...cur, submitted: true, session: app.session, at: Date.now() } })
      return { logged: true, company: app.company, role: { id: snap.role_id, company: app.company, title: app.title }, session: app.session }
    }
    case 'fill-page': {
      // "Fill this page" on a site the extension doesn't run on by itself: Chrome asked me for access
      // to this one site (in the side panel, on my click); then the same fill engine runs there.
      await chrome.scripting.executeScript({ target: { tabId: msg.tabId, allFrames: true }, files: ['page.js'], world: 'MAIN' })
      await chrome.scripting.executeScript({ target: { tabId: msg.tabId, allFrames: true }, files: ['content.js'] })
      return { ok: true }
    }
    case 'workday-account':
      return api('/api/ext/workday-account', { method: 'POST', body: JSON.stringify({ url: msg.url, company: msg.company }) })
    case 'capture':
      return api('/api/ext/capture', { method: 'POST', body: JSON.stringify({ url: msg.url, html: msg.html }) })
    case 'simplify':
      // My Simplify tracker's text: the app marks the jobs it lists as applied.
      return api('/api/ext/simplify', { method: 'POST', body: JSON.stringify({ url: msg.url, text: msg.text, json: msg.json, source_url: msg.source_url }) })
    case 'session':
      return api('/api/sessions/current')
    case 'already-applied':
      // The site itself says I applied before: log it (no answers to save; they were sent back then).
      return api('/api/ext/submitted', {
        method: 'POST',
        body: JSON.stringify({ role_id: msg.role_id, values: [], url: `${msg.url} (the site said you had already applied)` }),
      })
    case 'session-next': {
      // Opens the next role in a new tab (the app opens it, like Apply); skip = move on without applying.
      // If I clicked Submit on this role, it's logged as applied even when I press Skip.
      const logged = tabId != null && (await logClickedSubmit(tabId, msg.role_id).catch(() => false))
      const applied = !!msg.applied || logged
      return api(`/api/sessions/${msg.id}/next`, { method: 'POST', body: JSON.stringify({ skip: !!msg.skip && !applied, applied }) })
    }
    case 'session-stop':
      return api(`/api/sessions/${msg.id}/stop`, { method: 'POST' })
    case 'open-app': {
      const { app } = await settings()
      await chrome.tabs.create({ url: app })
      return { ok: true }
    }
  }
  return { error: `Unknown message ${msg.type}` }
}

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  handle(msg, sender).then(reply, (e: Error) => reply({ error: e.message }))
  return true // async reply
})

chrome.tabs.onRemoved.addListener((tabId) => {
  // Closing the tab after clicking Submit: log it before forgetting the tab.
  void logClickedSubmit(tabId)
    .catch(() => false)
    .finally(() => chrome.storage.session.remove([tabKey(tabId), snapKey(tabId)]))
})

chrome.runtime.onInstalled.addListener(async (details) => {
  await chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => {})
  if (details.reason === 'install') await chrome.tabs.create({ url: chrome.runtime.getURL('setup.html') })
})

export {}
