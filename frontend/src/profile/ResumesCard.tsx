import { useCallback, useEffect, useState } from 'react'
import { api } from '../api'
import { Chip, btnCls, cx, primaryBtnCls, useToast } from '../components/ui'

// Phase 7: one resume per role type, built from this profile. Each variant picks its entries, bullets
// and section order; the text is copied from the profile exactly. A built resume is only sent with
// applications after "Use".

interface Entry { title: string; index: number; shown: boolean; bullets: { text: string; shown: boolean }[] }
interface Generated { path: string; pages: number; built_at: string; stale: boolean }
export interface Variant {
  variant: string
  label: string
  category: string | null
  open_roles: number | null
  in_use: string
  using_generated: boolean
  generated: Generated | null
  layout: { order: string[]; hide: string[] }
  sections: { projects: Entry[]; experience: Entry[] }
}
interface Resp { variants: Variant[]; sections: Record<string, string> }

export function ResumesCard({ rev, dirty, onProfileChanged }: { rev: number; dirty: boolean; onProfileChanged: () => void }) {
  const toast = useToast()
  const [data, setData] = useState<Resp | null>(null)
  const [pick, setPick] = useState('software')
  const [busy, setBusy] = useState(false)

  const load = useCallback(() => api<Resp>('/api/resumes').then(setData).catch((e: Error) => toast(e.message, { tone: 'error' })), [toast])
  useEffect(() => { load() }, [load, rev])

  const call = async (path: string, init: RequestInit & { json?: unknown }, done?: string) => {
    setBusy(true)
    try {
      setData(await api<Resp>(path, init))
      onProfileChanged()
      if (done) toast(done)
    } catch (e) {
      toast((e as Error).message, { tone: 'error' })
    } finally {
      setBusy(false)
    }
  }

  if (!data) return null
  const v = data.variants.find((x) => x.variant === pick) ?? data.variants[0]
  const save = (body: object) => call(`/api/resumes/${v.variant}`, { method: 'PUT', json: body })
  const hidden = new Set(v.layout.hide)
  const toggleBullet = (t: string) => save({ hide: hidden.has(t) ? v.layout.hide.filter((h) => h !== t) : [...v.layout.hide, t] })
  const move = (i: number, d: number) => {
    const o = [...v.layout.order]
    ;[o[i], o[i + d]] = [o[i + d], o[i]]
    save({ order: o })
  }
  const g = v.generated
  const locked = dirty || busy

  return (
    <section aria-label="Resumes by role type" className="rounded-lg border border-zinc-200 p-4 text-sm dark:border-zinc-800">
      <h2 className="mb-1 font-semibold">Resumes by role type</h2>
      <p className="text-zinc-600 dark:text-zinc-400">
        Each role gets the resume for its category. Pick what each one shows; the words are copied from your profile exactly.
        A built resume is sent only after you press <strong>Use</strong>.
      </p>
      {dirty && <p className="mt-2 text-xs text-amber-700">Save your profile edits first; these choices are saved to the same file.</p>}

      <div role="tablist" className="mt-3 flex flex-wrap gap-1">
        {data.variants.map((x) => (
          <button key={x.variant} type="button" role="tab" aria-selected={x.variant === v.variant}
            className={cx(btnCls, x.variant === v.variant && 'border-zinc-900 dark:border-zinc-100')} onClick={() => setPick(x.variant)}>
            {x.label}{x.open_roles != null && <span className="ml-1 text-xs text-zinc-500">{x.open_roles}</span>}
          </button>
        ))}
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-2 text-xs" data-testid="resume-status">
        <span>Sent now:</span>
        {v.in_use ? <Chip tone={v.using_generated ? 'green' : 'blue'}>{v.using_generated ? 'this built resume' : `your upload (${v.in_use})`}</Chip>
          : <Chip>{v.variant === 'default' ? 'nothing' : 'the default resume'}</Chip>}
        {g && <Chip tone={g.pages > 1 ? 'amber' : 'zinc'}>{g.pages} page{g.pages === 1 ? '' : 's'}</Chip>}
        {g?.stale && <Chip tone="amber">preview out of date</Chip>}
        {v.category && <span className="text-zinc-500">for {v.category} roles</span>}
      </div>

      <div className="mt-3 grid gap-4 lg:grid-cols-[1fr_minmax(0,1.1fr)]">
        <fieldset disabled={locked} className="space-y-3">
          <div>
            <h3 className="text-xs font-semibold uppercase text-zinc-500">Section order</h3>
            <ol className="mt-1 space-y-1">
              {v.layout.order.map((s, i) => (
                <li key={s} className="flex items-center gap-2">
                  <span className="w-36">{data.sections[s]}</span>
                  <button type="button" aria-label={`Move ${data.sections[s]} up`} className="text-xs disabled:opacity-30" disabled={i === 0} onClick={() => move(i, -1)}>▲</button>
                  <button type="button" aria-label={`Move ${data.sections[s]} down`} className="text-xs disabled:opacity-30" disabled={i === v.layout.order.length - 1} onClick={() => move(i, 1)}>▼</button>
                </li>
              ))}
            </ol>
          </div>
          {(['projects', 'experience'] as const).map((sec) => (
            <div key={sec}>
              <h3 className="text-xs font-semibold uppercase text-zinc-500">{sec === 'projects' ? 'Projects' : 'Experience'}</h3>
              {v.sections[sec].length === 0 && <p className="text-xs text-zinc-500">None in your profile yet.</p>}
              {v.sections[sec].map((e) => (
                <div key={e.index} className="mt-1">
                  <label className="flex items-center gap-2 font-medium">
                    <input type="checkbox" checked={e.shown} disabled={v.variant === 'default'}
                      onChange={() => save({ entries: { [sec]: { [e.index]: !e.shown } } })} />
                    {e.title || '(untitled)'}
                  </label>
                  {e.shown && (
                    <ul className="ml-6 mt-0.5 space-y-0.5">
                      {e.bullets.map((b) => (
                        <li key={b.text}>
                          <label className="flex items-start gap-2 text-xs">
                            <input type="checkbox" className="mt-0.5" checked={b.shown} onChange={() => toggleBullet(b.text)} />
                            <span className={cx(!b.shown && 'text-zinc-400 line-through')}>{b.text}</span>
                          </label>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              ))}
            </div>
          ))}
          <div className="flex flex-wrap gap-2 pt-1">
            <button type="button" className={btnCls} onClick={() => call(`/api/resumes/${v.variant}/build`, { method: 'POST' }, 'Preview built')}>
              {g ? 'Rebuild preview' : 'Build preview'}
            </button>
            <button type="button" className={primaryBtnCls} disabled={locked || (v.using_generated && !g?.stale)}
              onClick={() => call(`/api/resumes/${v.variant}/use`, { method: 'POST' }, `${v.label} resume will be sent from now on`)}>
              {v.using_generated ? 'In use' : `Use for ${v.variant === 'default' ? 'every other role' : `${v.label} roles`}`}
            </button>
          </div>
          {v.in_use && !v.using_generated && (
            <p className="text-xs text-zinc-500">Your uploaded PDF stays in use until you press Use; uploading again in Documents switches back.</p>
          )}
        </fieldset>
        <div>
          {g ? (
            <iframe title={`${v.label} resume preview`} src={`/api/resumes/${v.variant}/pdf?t=${encodeURIComponent(g.built_at)}`}
              className="h-[34rem] w-full rounded border border-zinc-200 dark:border-zinc-800" />
          ) : (
            <p className="rounded border border-dashed border-zinc-300 p-6 text-center text-xs text-zinc-500 dark:border-zinc-700">
              Build a preview to see it here.
            </p>
          )}
        </div>
      </div>
    </section>
  )
}
