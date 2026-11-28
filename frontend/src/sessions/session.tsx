import { useCallback, useEffect, useState } from 'react'
import { api } from '../api'
import { btnCls, cx, primaryBtnCls, useToast } from '../components/ui'

export interface Session {
  id: number
  status: 'active' | 'done' | 'stopped'
  position: number
  total: number
  left: number
  applied: number
  skipped: number
  current: { id: string; company: string; title: string; url: string; tier: string } | null
  roles: { id: string; company: string; title: string; outcome: string | null }[]
  open_note?: string | null
}

/** Start an apply session: the app opens the first role; Next role (here or in the extension) opens the next. */
export async function startSession(roleIds?: string[]): Promise<Session> {
  const r = await api<{ session: Session }>('/api/sessions', { method: 'POST', json: roleIds ? { role_ids: roleIds } : {} })
  window.dispatchEvent(new Event('session-changed'))
  return r.session
}

/** Shown under the header on every tab while a session is running. */
export function SessionBanner() {
  const toast = useToast()
  const [s, setS] = useState<Session | null>(null)
  const load = useCallback(() => {
    api<{ session: Session | null }>('/api/sessions/current').then((r) => setS(r.session)).catch(() => {})
  }, [])
  useEffect(() => {
    load()
    const t = window.setInterval(() => document.visibilityState === 'visible' && load(), 5000)
    window.addEventListener('session-changed', load)
    window.addEventListener('focus', load)
    return () => {
      window.clearInterval(t)
      window.removeEventListener('session-changed', load)
      window.removeEventListener('focus', load)
    }
  }, [load])

  if (!s || !s.current) return null
  const act = async (path: string, json?: object) => {
    try {
      const r = await api<{ session: Session | null }>(`/api/sessions/${s.id}/${path}`, { method: 'POST', json })
      setS(r.session?.status === 'active' ? r.session : null)
      if (r.session?.status === 'done') toast(`Session finished: ${r.session.applied} applied, ${r.session.skipped} skipped`)
      window.dispatchEvent(new Event('session-changed'))
    } catch (e) {
      toast((e as Error).message, { tone: 'error' })
    }
  }
  return (
    <div data-testid="session-banner" className="flex flex-wrap items-center gap-3 border-b border-sky-200 bg-sky-50 px-4 py-2 text-sm dark:border-sky-900 dark:bg-sky-950">
      <span>
        <strong>Apply session</strong> {s.position + 1} of {s.total}: <strong>{s.current.company}</strong> · {s.current.title}
      </span>
      <span className="text-xs text-zinc-500">{s.applied} applied · {s.skipped} skipped · {s.left} left</span>
      <span className="ml-auto flex gap-2">
        {/* Pressing it means I applied: sites the extension doesn't run on (Avature, iCIMS…) can't tell the app. */}
        <button type="button" className={cx(primaryBtnCls)} title="Logs this role as Applied, then moves on" onClick={() => act('next', { applied: true })}>
          {s.left ? 'Applied · next role' : 'Applied · finish'}
        </button>
        <button type="button" className={btnCls} onClick={() => act('next', { skip: true })}>Skip</button>
        <button type="button" className={btnCls} onClick={() => act('stop')}>Stop</button>
      </span>
    </div>
  )
}
