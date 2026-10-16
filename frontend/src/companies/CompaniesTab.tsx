import { useEffect, useMemo, useState } from 'react'
import { api, type CompaniesResponse, type Company } from '../api'
import { Chip, Toggle, cx, inputCls, useToast } from '../components/ui'
import { openRolesFor } from '../roles/persist'

const STATUS_TONE: Record<string, 'green' | 'blue' | 'violet' | 'amber' | 'red' | 'zinc'> = {
  Works: 'green',
  'Moved - new link': 'blue',
  'Acquired or renamed - new link': 'violet',
  'Acquired - no careers link found': 'amber',
  'Site up, no careers page': 'amber',
  'Company gone': 'red',
}

type Patch = Partial<Pick<Company, 'watch' | 'notes'>> | { manual: 'works' | 'broken'; new_link?: string }

export function CompaniesTab() {
  const toast = useToast()
  const [data, setData] = useState<CompaniesResponse | null>(null)
  const [q, setQ] = useState('')
  const [onlyWatched, setOnlyWatched] = useState(false)
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({ 'Company gone': true })

  useEffect(() => {
    api<CompaniesResponse>('/api/companies').then(setData).catch((e: Error) => toast(e.message, { tone: 'error' }))
  }, [toast])

  const reload = () => api<CompaniesResponse>('/api/companies').then(setData)
  const patch = async (name: string, change: Patch) => {
    if (!('manual' in change)) setData((d) => d && { ...d, companies: d.companies.map((c) => (c.name === name ? { ...c, ...change } : c)) })
    try {
      await api(`/api/companies/${encodeURIComponent(name)}`, { method: 'PATCH', json: change })
      if ('manual' in change) {
        await reload()
        toast(`Saved your check of ${name}`)
      }
    } catch (e) {
      toast(`Couldn't save: ${(e as Error).message}`, { tone: 'error' })
    }
  }

  const groups = useMemo(() => {
    if (!data) return []
    const ql = q.trim().toLowerCase()
    const shown = data.companies.filter((c) => (!ql || c.name.toLowerCase().includes(ql)) && (!onlyWatched || c.watch))
    return data.groups.map((g) => ({ name: g, items: shown.filter((c) => c.group === g) }))
  }, [data, q, onlyWatched])

  if (!data) return <p className="p-6 text-sm text-zinc-500">Loading…</p>
  const blocked = data.companies.filter((c) => c.blocked).length

  return (
    <div className="min-h-0 flex-1 overflow-auto">
      <div className="sticky top-0 z-10 flex flex-wrap items-center gap-3 border-b border-zinc-200 bg-white px-4 py-2 text-sm dark:border-zinc-800 dark:bg-zinc-950">
        <input type="search" aria-label="Search companies" placeholder="Search companies" value={q} onChange={(e) => setQ(e.target.value)} className={cx(inputCls, 'w-64')} />
        <Toggle on={onlyWatched} onClick={() => setOnlyWatched(!onlyWatched)}>Watched only</Toggle>
        <span className="text-xs text-zinc-500">
          {data.companies.length} companies from the easy-application list
          {data.last_verified_at && ` · links checked ${new Date(data.last_verified_at).toLocaleDateString()}`}
          {blocked > 0 && ` · ${blocked} sites block automated checks (marked “check by hand”)`}
        </span>
      </div>
      {groups.map((g) => (
        <section key={g.name} aria-label={g.name} className="border-b border-zinc-200 dark:border-zinc-800">
          <h2 className="sticky top-[49px] z-[5] bg-zinc-50 px-4 py-2 text-sm font-semibold dark:bg-zinc-900">
            <button type="button" aria-expanded={!collapsed[g.name]} onClick={() => setCollapsed((c) => ({ ...c, [g.name]: !c[g.name] }))}>
              {collapsed[g.name] ? '▸' : '▾'} {g.name} <span className="font-normal text-zinc-500">{g.items.length}</span>
            </button>
          </h2>
          {!collapsed[g.name] && (
            <ul>
              {g.items.map((c) => (
                <CompanyRow key={c.name} c={c} onPatch={patch} />
              ))}
            </ul>
          )}
        </section>
      ))}
    </div>
  )
}

function CompanyRow({ c, onPatch }: { c: Company; onPatch: (name: string, change: Patch) => void }) {
  const [editing, setEditing] = useState(false)
  const [newLink, setNewLink] = useState('')
  const s27 = c.summer2027_open ?? 0
  return (
    <li data-testid="company-row" className="grid grid-cols-[minmax(160px,220px)_1fr_auto] gap-x-4 gap-y-1 border-t border-zinc-100 px-4 py-2.5 text-sm dark:border-zinc-900">
      <div>
        <div className="flex items-center gap-1.5 font-medium">
          {c.name}
          {c.is_easy && <Chip tone="green" title={`Application system: ${c.systems.join(', ')}`}>Easy</Chip>}
        </div>
        <div className="text-xs text-zinc-500">{c.location_2018}</div>
      </div>
      <div className="min-w-0 space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          {c.working_link ? (
            <a href={c.working_link} target="_blank" rel="noreferrer" className="truncate text-sky-700 hover:underline dark:text-sky-400">
              {c.working_link.replace(/^https?:\/\/(www\.)?/, '').slice(0, 60)}
            </a>
          ) : (
            <span className="text-zinc-400">No working link</span>
          )}
          <Chip tone={STATUS_TONE[c.link_status] ?? 'zinc'}>{c.link_status}</Chip>
          {c.blocked && <Chip tone="amber" title={c.problem ?? ''}>Check by hand</Chip>}
          {c.checked_by_hand && <Chip tone="green">Checked by you</Chip>}
          {c.systems.length > 0 && (
            <Chip title={c.still_easy ? `Still Easy apply: ${c.still_easy}` : undefined}>{c.systems.join(', ')}</Chip>
          )}
        </div>
        <div className="flex flex-wrap gap-x-3 text-xs text-zinc-600 dark:text-zinc-400">
          {s27 > 0 && (
            <button type="button" className="font-medium text-emerald-700 hover:underline dark:text-emerald-400" onClick={() => openRolesFor(c.name)}>
              {s27} open Summer 2027 role{s27 > 1 ? 's' : ''}
              {c.summer2027_easy_apply ? ` (${c.summer2027_easy_apply} Easy apply)` : ''} →
            </button>
          )}
          {(c.ats_interns_open ?? 0) > 0 && (
            <span title={c.ats_intern_titles.join('\n')}>
              {c.ats_interns_open} internship{c.ats_interns_open! > 1 ? 's' : ''} on its {c.ats_system} board
            </span>
          )}
          {c.successor_note && (
            <span>
              {c.successor_note}
              {c.successor_names.length > 0 && (c.successor_summer2027_open ?? 0) > 0 && (
                <>
                  {' · '}
                  <button type="button" className="text-violet-700 hover:underline dark:text-violet-400" onClick={() => openRolesFor(c.successor_names[0])}>
                    {c.successor_summer2027_open} Summer 2027 roles at {c.successor_names.join(' / ')} →
                  </button>
                </>
              )}
            </span>
          )}
          {s27 === 0 && (c.open_any_term ?? 0) > 0 && <span>{c.open_any_term} open for other terms</span>}
        </div>
        <div className="text-[11px] text-zinc-500" title={c.link_note ?? ''}>
          Checked {c.checked_at ? new Date(c.checked_at).toLocaleDateString() : '—'} · {c.checked_by}
          {c.link_note && <span className="ml-1 line-clamp-1 inline">· {c.link_note}</span>}
        </div>
        {c.blocked && (
          <div data-testid="manual-check" className="flex flex-wrap items-center gap-2 rounded bg-amber-50 p-2 text-xs dark:bg-amber-950">
            <span>This site blocks automated checks. Open the link, then:</span>
            <button type="button" className="rounded border border-emerald-600 px-2 py-0.5 text-emerald-800 dark:text-emerald-300" onClick={() => onPatch(c.name, { manual: 'works' })}>It works</button>
            <span>or it's broken; working careers link (optional):</span>
            <input aria-label={`New link for ${c.name}`} value={newLink} onChange={(e) => setNewLink(e.target.value)} placeholder="https://…" className={cx(inputCls, 'w-56 py-0.5 text-xs')} />
            <button type="button" className="rounded border border-red-500 px-2 py-0.5 text-red-700 dark:text-red-300" onClick={() => onPatch(c.name, { manual: 'broken', new_link: newLink })}>Broken</button>
          </div>
        )}
        {editing ? (
          <textarea
            aria-label={`Notes for ${c.name}`}
            defaultValue={c.notes ?? ''}
            autoFocus
            rows={2}
            onBlur={(e) => {
              onPatch(c.name, { notes: e.target.value })
              setEditing(false)
            }}
            className={cx(inputCls, 'w-full text-xs')}
          />
        ) : (
          c.notes && <p className="text-xs italic text-zinc-600 dark:text-zinc-400">{c.notes}</p>
        )}
      </div>
      <div className="flex items-start gap-2">
        <button type="button" className="text-xs text-zinc-500 hover:text-zinc-900 dark:hover:text-zinc-100" onClick={() => setEditing(true)}>
          {c.notes ? 'Edit note' : 'Add note'}
        </button>
        <Toggle on={c.watch} onClick={() => onPatch(c.name, { watch: !c.watch })}>{c.watch ? 'Watching' : 'Watch'}</Toggle>
      </div>
    </li>
  )
}
