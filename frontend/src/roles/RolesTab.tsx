import {
  createColumnHelper,
  createSortedRowModel,
  rowSortingFeature,
  sortFn_alphanumeric,
  sortFn_basic,
  sortFn_text,
  tableFeatures,
  useTable,
  type SortingState,
} from '@tanstack/react-table'
import { useVirtualizer } from '@tanstack/react-virtual'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { startSession } from '../sessions/session'
import { api, type Application, type Role, type RolesResponse, type Tier } from '../api'
import { Chip, Modal, Stars, Toggle, btnCls, cx, inputCls, primaryBtnCls, useToast } from '../components/ui'
import { CATEGORIES, CATEGORY_SHORT, DEFAULT_FILTERS, SPONSORSHIP, ago, matches, type Filters, type View } from './filters'
import { loadFilters, saveFilters } from './persist'

const features = tableFeatures({
  rowSortingFeature,
  sortedRowModel: createSortedRowModel(),
  sortFns: { alphanumeric: sortFn_alphanumeric, basic: sortFn_basic, text: sortFn_text },
})
const col = createColumnHelper<typeof features, Role>()
const columns = col.columns([
  col.accessor('company', { header: 'Company', sortFn: 'text' }),
  col.accessor('title', { header: 'Role', sortFn: 'text' }),
  col.accessor((r) => r.locations[0] ?? '', { id: 'locations', header: 'Locations', sortFn: 'text' }),
  col.accessor('date_posted', { header: 'Posted', sortFn: 'basic', sortDescFirst: true }),
  col.accessor('category', { header: 'Category', sortFn: 'text' }),
  col.accessor('system', { header: 'System', sortFn: 'text' }),
  col.accessor((r) => (r.is_new ? 2 : 0) + (r.on_easy_list ? 1 : 0), { id: 'badges', header: 'Badges', sortFn: 'basic', sortDescFirst: true }),
  col.accessor('priority', { header: 'Priority', sortFn: 'basic', sortDescFirst: true }),
])

const GRID = 'grid grid-cols-[140px_minmax(190px,1fr)_130px_64px_96px_104px_84px_60px_262px] items-center gap-x-2 px-4'
const ROW_H = 44
const HEADER_H = 44

type Item = { kind: 'header'; tier: Tier; count: number } | { kind: 'role'; role: Role }

export interface RolesTabProps {
  reloadToken: number
  onApply: (role: Role) => void
  onPrep: (role: Role) => void
  onFiltersChange?: (f: Filters) => void
}

export function RolesTab({ reloadToken, onApply, onPrep, onFiltersChange }: RolesTabProps) {
  const toast = useToast()
  const [data, setData] = useState<RolesResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [filters, setFilters] = useState<Filters>(loadFilters)
  const [sorting, setSorting] = useState<SortingState>([{ id: 'date_posted', desc: true }])
  const [otherOpen, setOtherOpen] = useState(true)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [notesFor, setNotesFor] = useState<Role | null>(null)
  const searchRef = useRef<HTMLInputElement>(null)
  const scrollRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    api<RolesResponse>('/api/roles')
      .then((d) => {
        setData(d)
        setError(null)
      })
      .catch((e: Error) => setError(e.message))
  }, [reloadToken])

  // The server's saved filters (which also drive Today and background prep) win over this browser's copy;
  // nothing is saved back until they've been read, so opening the tab never undoes them.
  const [loaded, setLoaded] = useState(false)
  useEffect(() => {
    api<{ value: Partial<Filters> | null }>('/api/settings/roles.filters')
      .then((r) => { if (r.value) setFilters((f) => ({ ...DEFAULT_FILTERS, ...r.value, q: f.q })) })
      .catch(() => {})
      .finally(() => setLoaded(true))
  }, [])

  useEffect(() => {
    if (!loaded) return
    saveFilters(filters)
    onFiltersChange?.(filters)
  }, [filters, onFiltersChange, loaded])

  const nowSec = Date.now() / 1000
  const staleSec = (data?.stale_warning_weeks ?? 6) * 7 * 86400
  const filtered = useMemo(
    () => (data ? data.roles.filter((r) => matches(r, filters, Date.now() / 1000)) : []),
    [data, filters],
  )
  const table = useTable({ features, columns, data: filtered, state: { sorting }, onSortingChange: setSorting, getRowId: (r) => r.id })
  const sorted = table.getRowModel().rows.map((r) => r.original)
  const easy = sorted.filter((r) => r.tier === 'Easy apply')
  const other = sorted.filter((r) => r.tier !== 'Easy apply')

  const items: Item[] = useMemo(
    () => [
      { kind: 'header', tier: 'Easy apply', count: easy.length },
      ...easy.map((role): Item => ({ kind: 'role', role })),
      { kind: 'header', tier: 'Everything else', count: other.length },
      ...(otherOpen ? other.map((role): Item => ({ kind: 'role', role })) : []),
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [sorted, otherOpen],
  )

  const virtualizer = useVirtualizer({
    count: items.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: (i) => (items[i].kind === 'header' ? HEADER_H : ROW_H),
    getItemKey: (i) => {
      const it = items[i]
      return it.kind === 'header' ? `h-${it.tier}` : it.role.id
    },
    overscan: 10,
  })

  const patchRole = useCallback((id: string, change: Partial<Role>) => {
    setData((d) => d && { ...d, roles: d.roles.map((r) => (r.id === id ? { ...r, ...change } : r)) })
  }, [])

  const setState = useCallback(
    async (role: Role, change: { priority?: number; notes?: string; skipped?: boolean }) => {
      patchRole(role.id, change)
      try {
        await api(`/api/roles/${role.id}/state`, { method: 'PATCH', json: change })
      } catch (e) {
        patchRole(role.id, { priority: role.priority, notes: role.notes, skipped: role.skipped })
        toast(`Couldn't save: ${(e as Error).message}`, { tone: 'error' })
      }
    },
    [patchRole, toast],
  )

  const markApplied = useCallback(
    async (role: Role) => {
      if (role.application_id) return
      try {
        const app = await api<Application>('/api/applications', { method: 'POST', json: { role_id: role.id } })
        patchRole(role.id, { application_id: app.id, application_status: app.status })
        toast(`Logged: ${role.company}, ${role.title}`, {
          action: {
            label: 'Undo',
            run: () => {
              api(`/api/applications/${app.id}`, { method: 'DELETE' }).then(() =>
                patchRole(role.id, { application_id: null, application_status: null }),
              )
            },
          },
        })
      } catch (e) {
        toast(`Couldn't log it: ${(e as Error).message}`, { tone: 'error' })
      }
    },
    [patchRole, toast],
  )

  const skip = useCallback(
    (role: Role) => {
      const to = !role.skipped
      setState(role, { skipped: to })
      if (to) toast(`Skipped ${role.company}`, { action: { label: 'Undo', run: () => setState({ ...role, skipped: true }, { skipped: false }) } })
    },
    [setState, toast],
  )

  // ---- keyboard: j/k move, o open, a mark applied, p prep, s skip, / search ----
  const roleItems = items.flatMap((it, i) => (it.kind === 'role' ? [{ role: it.role, index: i }] : []))
  const selIdx = roleItems.findIndex((x) => x.role.id === selectedId)
  const keyState = useRef({ roleItems, selIdx })
  keyState.current = { roleItems, selIdx }
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement
      if (e.metaKey || e.ctrlKey || e.altKey || t.closest('input, textarea, select, [role=dialog]')) return
      const { roleItems, selIdx } = keyState.current
      const sel = roleItems[selIdx]?.role
      const move = (to: number) => {
        const next = roleItems[Math.max(0, Math.min(roleItems.length - 1, to))]
        if (!next) return
        setSelectedId(next.role.id)
        virtualizer.scrollToIndex(next.index, { align: 'auto' })
      }
      if (e.key === '/') {
        e.preventDefault()
        searchRef.current?.focus()
      } else if (e.key === 'j') move(selIdx + 1)
      else if (e.key === 'k') move(selIdx < 0 ? 0 : selIdx - 1)
      else if (sel && e.key === 'o') onApply(sel)
      else if (sel && e.key === 'a') markApplied(sel)
      else if (sel && e.key === 'p') onPrep(sel)
      else if (sel && e.key === 's') skip(sel)
      else return
      e.preventDefault()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [virtualizer, onApply, onPrep, markApplied, skip])

  const set = <K extends keyof Filters>(k: K, v: Filters[K]) => setFilters((f) => ({ ...f, [k]: v }))

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {/* filter bar */}
      <div className="space-y-2 border-b border-zinc-200 px-4 py-3 dark:border-zinc-800">
        <div className="flex flex-wrap items-center gap-2">
          <input
            ref={searchRef}
            type="search"
            aria-label="Search roles"
            placeholder="Search company, role, location  ( / )"
            value={filters.q}
            onChange={(e) => set('q', e.target.value)}
            onKeyDown={(e) => e.key === 'Escape' && (e.target as HTMLInputElement).blur()}
            className={cx(inputCls, 'w-72')}
          />
          <input
            aria-label="Location"
            placeholder="Location"
            value={filters.location}
            onChange={(e) => set('location', e.target.value)}
            className={cx(inputCls, 'w-36')}
          />
          <Toggle on={filters.remote} onClick={() => set('remote', !filters.remote)}>Remote</Toggle>
          <Toggle on={filters.usOnly} onClick={() => set('usOnly', !filters.usOnly)}>US only</Toggle>
          <select aria-label="Degree" value={filters.degree} onChange={(e) => set('degree', e.target.value as Filters['degree'])} className={inputCls}>
            <option value="bachelors">Bachelor's or none listed</option>
            <option value="any">Any degree</option>
          </select>
          <select
            aria-label="Posted within"
            value={filters.postedWithin ?? ''}
            onChange={(e) => set('postedWithin', e.target.value ? Number(e.target.value) : null)}
            className={inputCls}
          >
            <option value="">Posted any time</option>
            {[3, 7, 14, 30].map((d) => (
              <option key={d} value={d}>Last {d} days</option>
            ))}
          </select>
          <select aria-label="Sponsorship" value={filters.sponsorship} onChange={(e) => set('sponsorship', e.target.value)} className={inputCls}>
            {SPONSORSHIP.map((s) => (
              <option key={s.value} value={s.value}>{s.label}</option>
            ))}
          </select>
          <button type="button" className={btnCls} onClick={() => setFilters({ ...DEFAULT_FILTERS })}>Reset</button>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {CATEGORIES.map((c) => (
            <Toggle
              key={c}
              on={filters.categories.includes(c)}
              onClick={() => set('categories', filters.categories.includes(c) ? filters.categories.filter((x) => x !== c) : [...filters.categories, c])}
            >
              {CATEGORY_SHORT[c]}
            </Toggle>
          ))}
          <span className="mx-1 h-4 w-px bg-zinc-300 dark:bg-zinc-700" />
          <Toggle on={filters.hideApplied} onClick={() => set('hideApplied', !filters.hideApplied)}>Hide applied</Toggle>
          <Toggle on={filters.hideSkipped} onClick={() => set('hideSkipped', !filters.hideSkipped)}>Hide skipped</Toggle>
          <Toggle on={filters.onlyNew} onClick={() => set('onlyNew', !filters.onlyNew)}>Only new</Toggle>
          <span className="mx-1 h-4 w-px bg-zinc-300 dark:bg-zinc-700" />
          {(['open', 'skipped', 'closed'] as View[]).map((v) => (
            <Toggle key={v} on={filters.view === v} onClick={() => set('view', v)}>
              {v === 'open' ? 'Open' : v === 'skipped' ? 'Skipped' : 'Closed'}
            </Toggle>
          ))}
          <button
            type="button"
            className={btnCls}
            title="Go through the roles shown here one by one (open, not applied to; first 25 in this order)"
            onClick={async () => {
              const ids = [...easy, ...other].filter((r) => r.is_open && !r.application_id).slice(0, 25).map((r) => r.id)
              try {
                const s = await startSession(ids)
                toast(`Session of ${s.total}: opened ${s.current?.company}`)
              } catch (e) {
                toast((e as Error).message, { tone: 'error' })
              }
            }}
          >
            Start session
          </button>
          <span data-testid="counts" className="ml-auto text-sm tabular-nums text-zinc-600 dark:text-zinc-400">
            Easy apply {easy.length.toLocaleString()} · Everything else {other.length.toLocaleString()}
          </span>
        </div>
      </div>

      {error && <p className="px-4 py-3 text-sm text-red-600">Couldn't load roles: {error}</p>}
      {!data && !error && <p className="px-4 py-3 text-sm text-zinc-500">Loading roles…</p>}

      {/* table */}
      <div ref={scrollRef} data-testid="roles-scroll" className="min-h-0 flex-1 overflow-auto">
        <div className="min-w-[1200px]">
          <div
            role="row"
            className={cx(GRID, 'sticky top-0 z-10 h-9 border-b border-zinc-200 bg-zinc-50 text-xs font-medium text-zinc-500 dark:border-zinc-800 dark:bg-zinc-900')}
          >
            {table.getHeaderGroups()[0].headers.map((h) => {
              const dir = h.column.getIsSorted()
              return (
                <button
                  key={h.id}
                  type="button"
                  onClick={h.column.getToggleSortingHandler()}
                  className="truncate text-left hover:text-zinc-900 dark:hover:text-zinc-100"
                  aria-sort={dir === 'asc' ? 'ascending' : dir === 'desc' ? 'descending' : 'none'}
                >
                  {String(h.column.columnDef.header)}
                  {dir === 'asc' ? ' ↑' : dir === 'desc' ? ' ↓' : ''}
                </button>
              )
            })}
            <span>Actions</span>
          </div>
          <div style={{ height: virtualizer.getTotalSize(), position: 'relative' }}>
            {virtualizer.getVirtualItems().map((vi) => {
              const it = items[vi.index]
              const style = { position: 'absolute' as const, top: 0, left: 0, right: 0, height: vi.size, transform: `translateY(${vi.start}px)` }
              if (it.kind === 'header') {
                const isEasy = it.tier === 'Easy apply'
                return (
                  <div key={vi.key} style={style} className="flex items-end border-b border-zinc-200 bg-white px-4 pb-1.5 dark:border-zinc-800 dark:bg-zinc-950">
                    <h2 className="flex items-center gap-2 text-sm font-semibold" data-testid={`section-${isEasy ? 'easy' : 'other'}`}>
                      {!isEasy && (
                        <button type="button" aria-expanded={otherOpen} aria-label="Toggle Everything else" onClick={() => setOtherOpen((o) => !o)} className="w-4 text-zinc-500">
                          {otherOpen ? '▾' : '▸'}
                        </button>
                      )}
                      {it.tier}
                      <span className="font-normal text-zinc-500">{it.count.toLocaleString()}</span>
                      {isEasy && <span className="text-xs font-normal text-zinc-500">one page, no account, resume upload fills most fields</span>}
                    </h2>
                  </div>
                )
              }
              const r = it.role
              const age = nowSec - r.date_posted
              const selected = r.id === selectedId
              return (
                <div
                  key={vi.key}
                  style={style}
                  role="row"
                  data-testid="role-row"
                  data-role-id={r.id}
                  aria-selected={selected}
                  onClick={() => setSelectedId(r.id)}
                  className={cx(
                    GRID,
                    'border-b border-zinc-100 text-sm dark:border-zinc-900',
                    selected ? 'bg-sky-50 dark:bg-sky-950/40' : 'hover:bg-zinc-50 dark:hover:bg-zinc-900/60',
                    r.skipped && 'opacity-60',
                  )}
                >
                  <span className="truncate font-medium" title={r.company}>{r.company}</span>
                  <a href={r.apply_url || r.url} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()} className="truncate hover:underline" title={r.title}>
                    {r.title}
                  </a>
                  <span className="truncate text-zinc-600 dark:text-zinc-400" title={r.locations.join(' · ')}>
                    {r.locations.join(' · ') || '—'}
                  </span>
                  <span className={cx('tabular-nums', age >= staleSec ? 'font-medium text-red-600' : 'text-zinc-600 dark:text-zinc-400')} title={new Date(r.date_posted * 1000).toLocaleDateString()}>
                    {ago(r.date_posted, nowSec)}
                  </span>
                  <span className="truncate text-xs text-zinc-600 dark:text-zinc-400" title={r.category}>{CATEGORY_SHORT[r.category] ?? r.category}</span>
                  <span><Chip tone={r.tier === 'Easy apply' ? 'green' : 'zinc'} title={r.tier_reason}>{r.system}</Chip></span>
                  <span className="flex gap-1 overflow-hidden">
                    {r.is_new && <Chip tone="blue">New</Chip>}
                    {r.on_easy_list && <Chip tone="violet" title="On the easy-application list">Easy list</Chip>}
                    {!r.is_open && <Chip tone="red">Closed</Chip>}
                  </span>
                  <Stars value={r.priority} onChange={(v) => setState(r, { priority: v })} label={`${r.company} ${r.title}`} />
                  <span className="flex items-center gap-1">
                    <button type="button" className={cx(primaryBtnCls, 'px-2 py-1 text-xs')} onClick={(e) => { e.stopPropagation(); onApply(r) }}>
                      Apply
                    </button>
                    {r.application_id ? (
                      <Chip tone="green" title="In My applications">{r.application_status ?? 'Applied'} ✓</Chip>
                    ) : (
                      <button type="button" className={btnCls} onClick={(e) => { e.stopPropagation(); markApplied(r) }}>
                        Mark applied
                      </button>
                    )}
                    <button type="button" className={btnCls} onClick={(e) => { e.stopPropagation(); onPrep(r) }}>Prep</button>
                    <button type="button" className={btnCls} onClick={(e) => { e.stopPropagation(); skip(r) }}>
                      {r.skipped ? 'Unskip' : 'Skip'}
                    </button>
                    <button
                      type="button"
                      aria-label={`Notes for ${r.company}`}
                      title={r.notes || 'Add a note'}
                      onClick={(e) => { e.stopPropagation(); setNotesFor(r) }}
                      className={cx('px-1 text-base leading-none', r.notes ? 'text-amber-600' : 'text-zinc-400 hover:text-zinc-700')}
                    >
                      ✎
                    </button>
                  </span>
                </div>
              )
            })}
          </div>
        </div>
      </div>

      {notesFor && <NotesModal role={notesFor} onClose={() => setNotesFor(null)} onSave={(notes) => setState(notesFor, { notes })} />}
    </div>
  )
}

function NotesModal({ role, onClose, onSave }: { role: Role; onClose: () => void; onSave: (notes: string) => void }) {
  const [text, setText] = useState(role.notes ?? '')
  return (
    <Modal title={`Notes: ${role.company}, ${role.title}`} onClose={onClose}>
      <textarea aria-label="Notes" value={text} onChange={(e) => setText(e.target.value)} rows={5} className={cx(inputCls, 'w-full')} />
      <div className="mt-3 flex justify-end gap-2">
        <button type="button" className={btnCls} onClick={onClose}>Cancel</button>
        <button type="button" className={primaryBtnCls} onClick={() => { onSave(text); onClose() }}>Save</button>
      </div>
    </Modal>
  )
}
