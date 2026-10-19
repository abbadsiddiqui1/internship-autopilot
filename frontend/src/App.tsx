import { useCallback, useEffect, useRef, useState } from 'react'
import { api, type Role, type Status } from './api'
import { Modal, ToastProvider, btnCls, cx, primaryBtnCls, useToast } from './components/ui'
import { ApplicationsTab } from './applications/ApplicationsTab'
import { CompaniesTab } from './companies/CompaniesTab'
import { SessionBanner } from './sessions/session'
import { PrepPanel } from './prep/PrepPanel'
import { ProfileTab } from './profile/ProfileTab'
import type { Filters } from './roles/filters'
import { RolesTab } from './roles/RolesTab'
import { TodayTab } from './today/TodayTab'

const TABS = [
  { id: 'roles', label: 'Roles' },
  { id: 'applications', label: 'My applications' },
  { id: 'companies', label: 'Companies' },
  { id: 'today', label: 'Today' },
  { id: 'profile', label: 'Profile & answers' },
] as const
type TabId = (typeof TABS)[number]['id']

const PENDING_KEY = 'apply.pending.v1'
interface Pending {
  role_id: string
  company: string
  title: string
  at: number
}

function readPending(): Pending | null {
  try {
    return JSON.parse(localStorage.getItem(PENDING_KEY) ?? 'null')
  } catch {
    return null
  }
}
function writePending(p: Pending | null) {
  try {
    if (p) localStorage.setItem(PENDING_KEY, JSON.stringify(p))
    else localStorage.removeItem(PENDING_KEY)
  } catch {
    /* ignore */
  }
}

function useHashTab(): [TabId, (t: TabId) => void] {
  const read = () => {
    const h = window.location.hash.replace('#', '')
    return (TABS.some((t) => t.id === h) ? h : 'roles') as TabId
  }
  const [tab, setTab] = useState<TabId>(read)
  useEffect(() => {
    const on = () => setTab(read())
    window.addEventListener('hashchange', on)
    return () => window.removeEventListener('hashchange', on)
  }, [])
  return [tab, (t) => (window.location.hash = t)]
}

export default function App() {
  return (
    <ToastProvider>
      <Shell />
    </ToastProvider>
  )
}

function Shell() {
  const toast = useToast()
  const [tab, setTab] = useHashTab()
  const [status, setStatus] = useState<Status | null>(null)
  const [reloadToken, setReloadToken] = useState(0)
  const [pending, setPending] = useState<Pending | null>(null)
  const [askSubmit, setAskSubmit] = useState(false)
  const reload = useCallback(() => setReloadToken((n) => n + 1), [])

  // status: poll fast while a sync runs
  useEffect(() => {
    let alive = true
    let timer: number
    let wasRunning = false
    const tick = async () => {
      try {
        const s = await api<Status>('/api/status')
        if (!alive) return
        setStatus(s)
        if (wasRunning && !s.sync_running) reload()
        wasRunning = s.sync_running
        timer = window.setTimeout(tick, s.sync_running ? 1000 : 60000)
      } catch {
        timer = window.setTimeout(tick, 10000)
      }
    }
    tick()
    const onSync = () => {
      window.clearTimeout(timer)
      wasRunning = true
      timer = window.setTimeout(tick, 300)
    }
    window.addEventListener('sync-started', onSync)
    return () => {
      alive = false
      window.clearTimeout(timer)
      window.removeEventListener('sync-started', onSync)
    }
  }, [reload])

  // "Did you submit?" the next time I come back after pressing Apply
  useEffect(() => {
    setPending(readPending())
    const onReturn = async () => {
      if (document.visibilityState !== 'visible') return
      const p = readPending()
      if (!p || Date.now() - p.at <= 2000) return
      // The extension may already have logged it from the confirmation page: then there's nothing to ask.
      try {
        const { applications } = await api<{ applications: { role_id: string | null }[] }>('/api/applications')
        if (applications.some((a) => a.role_id === p.role_id)) {
          writePending(null)
          setPending(null)
          return
        }
      } catch {
        /* ask anyway */
      }
      setPending(p)
      setAskSubmit(true)
    }
    window.addEventListener('focus', onReturn)
    document.addEventListener('visibilitychange', onReturn)
    return () => {
      window.removeEventListener('focus', onReturn)
      document.removeEventListener('visibilitychange', onReturn)
    }
  }, [])

  const openNoteShown = useRef(false)
  const onApply = useCallback(
    async (role: Role) => {
      try {
        const r = await api<{ open_note: string | null }>(`/api/roles/${role.id}/open`, { method: 'POST' })
        if (r.open_note && !openNoteShown.current) {
          openNoteShown.current = true // once per visit, so it doesn't nag on every Apply
          toast(r.open_note, { tone: 'error' })
        }
      } catch (e) {
        toast(`Couldn't open the link: ${(e as Error).message}`, { tone: 'error' })
        return
      }
      if (!role.application_id) {
        const p = { role_id: role.id, company: role.company, title: role.title, at: Date.now() }
        writePending(p)
        setPending(p)
      }
      window.dispatchEvent(new CustomEvent('apply-opened', { detail: role }))
    },
    [toast],
  )

  const onPrep = useCallback((role: Role) => {
    window.dispatchEvent(new CustomEvent('open-prep', { detail: role }))
  }, [])

  const answerSubmit = async (yes: boolean) => {
    const p = pending
    setAskSubmit(false)
    writePending(null)
    setPending(null)
    if (yes && p) {
      try {
        await api('/api/applications', { method: 'POST', json: { role_id: p.role_id } })
        toast(`Logged: ${p.company}, ${p.title}`)
        reload()
      } catch (e) {
        toast(`Couldn't log it: ${(e as Error).message}`, { tone: 'error' })
      }
    }
  }

  // Save the Roles filters on the server too, so notifications use the same filters.
  const saveTimer = useRef<number>(undefined)
  const onFiltersChange = useCallback((f: Filters) => {
    window.clearTimeout(saveTimer.current)
    saveTimer.current = window.setTimeout(() => {
      api('/api/settings/roles.filters', { method: 'PUT', json: { value: f } }).catch(() => {})
    }, 500)
  }, [])

  const startSync = async () => {
    await api('/api/sync', { method: 'POST' })
    window.dispatchEvent(new Event('sync-started'))
  }

  return (
    <div className="flex h-screen flex-col bg-white text-zinc-900 dark:bg-zinc-950 dark:text-zinc-100">
      <header className="flex flex-wrap items-center gap-x-6 gap-y-2 border-b border-zinc-200 px-4 py-2 dark:border-zinc-800">
        <h1 className="text-base font-semibold">Internship Autopilot</h1>
        <nav aria-label="Tabs" className="flex gap-1">
          {TABS.map((t) => (
            <a
              key={t.id}
              href={`#${t.id}`}
              aria-current={tab === t.id ? 'page' : undefined}
              onClick={(e) => {
                e.preventDefault()
                setTab(t.id)
              }}
              className={cx(
                'rounded px-3 py-1.5 text-sm',
                tab === t.id
                  ? 'bg-zinc-900 text-white dark:bg-zinc-100 dark:text-zinc-900'
                  : 'text-zinc-600 hover:bg-zinc-100 dark:text-zinc-400 dark:hover:bg-zinc-800',
              )}
            >
              {t.label}
            </a>
          ))}
        </nav>
        <div className="ml-auto flex items-center gap-3 text-xs text-zinc-500">
          {status?.last_sync_at && (
            <span title={`Upstream ${status.upstream_sha?.slice(0, 9)}`}>
              Synced {new Date(status.last_sync_at).toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })}
            </span>
          )}
          <button type="button" className={btnCls} disabled={status?.sync_running} onClick={startSync}>
            {status?.sync_running ? `${status.sync_step || 'Syncing'}…` : 'Sync now'}
          </button>
        </div>
      </header>

      {status?.error && (
        <div role="alert" className="border-b border-red-300 bg-red-50 px-4 py-2 text-sm text-red-800 dark:border-red-900 dark:bg-red-950 dark:text-red-200">
          <strong>Sync stopped:</strong> <span className="whitespace-pre-wrap">{status.error}</span>
          <span className="ml-2 text-red-600 dark:text-red-400">Roles shown are from the last good sync.</span>
        </div>
      )}
      {status?.warnings?.map((w) => (
        <div key={w} className="border-b border-amber-300 bg-amber-50 px-4 py-1.5 text-xs text-amber-900 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-200">
          {w}
        </div>
      ))}

      <SessionBanner />

      <main className="flex min-h-0 flex-1 flex-col">
        {tab === 'roles' && <RolesTab reloadToken={reloadToken} onApply={onApply} onPrep={onPrep} onFiltersChange={onFiltersChange} />}
        {tab === 'applications' && <ApplicationsTab reloadToken={reloadToken} />}
        {tab === 'companies' && <CompaniesTab />}
        {tab === 'today' && <TodayTab onApply={onApply} />}
        {tab === 'profile' && <ProfileTab />}
      </main>

      <PrepPanel />

      {askSubmit && pending && (
        <Modal title="Did you submit?" onClose={() => setAskSubmit(false)}>
          <p className="text-sm">
            {pending.company}: {pending.title}
          </p>
          <div className="mt-4 flex justify-end gap-2">
            <button type="button" className={btnCls} onClick={() => answerSubmit(false)}>Not yet</button>
            <button type="button" className={primaryBtnCls} onClick={() => answerSubmit(true)}>Yes, log it</button>
          </div>
        </Modal>
      )}
    </div>
  )
}
