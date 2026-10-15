import {
  DndContext,
  KeyboardSensor,
  PointerSensor,
  useDraggable,
  useDroppable,
  useSensor,
  useSensors,
  type DragEndEvent,
} from '@dnd-kit/core'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { api, type Application, type ApplicationsResponse } from '../api'
import { Chip, Modal, btnCls, cx, inputCls, primaryBtnCls, useToast } from '../components/ui'

type ViewMode = 'board' | 'table'

const FLAG_TONE: Record<string, 'amber' | 'red' | 'blue'> = { 'Follow up?': 'amber', 'OA due soon': 'red', 'Gone quiet': 'blue' }

export function ApplicationsTab({ reloadToken }: { reloadToken: number }) {
  const toast = useToast()
  const [data, setData] = useState<ApplicationsResponse | null>(null)
  const [mode, setMode] = useState<ViewMode>('board')
  const [editing, setEditing] = useState<Application | null>(null)
  const [adding, setAdding] = useState(false)

  const load = useCallback(() => {
    api<ApplicationsResponse>('/api/applications').then(setData).catch((e: Error) => toast(e.message, { tone: 'error' }))
  }, [toast])
  useEffect(load, [load, reloadToken])

  const save = useCallback(
    async (id: number, change: Partial<Application>) => {
      setData((d) => d && { ...d, applications: d.applications.map((a) => (a.id === id ? { ...a, ...change } : a)) })
      try {
        await api(`/api/applications/${id}`, { method: 'PATCH', json: change })
      } catch (e) {
        toast(`Couldn't save: ${(e as Error).message}`, { tone: 'error' })
      }
      load()
    },
    [load, toast],
  )

  if (!data) return <p className="p-6 text-sm text-zinc-500">Loading…</p>

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <StatsStrip data={data} />
      <div className="flex items-center gap-2 border-b border-zinc-200 px-4 py-2 dark:border-zinc-800">
        <div role="tablist" className="flex gap-1">
          {(['board', 'table'] as ViewMode[]).map((m) => (
            <button
              key={m}
              role="tab"
              aria-selected={mode === m}
              type="button"
              onClick={() => setMode(m)}
              className={cx('rounded px-3 py-1 text-sm', mode === m ? 'bg-zinc-200 font-medium dark:bg-zinc-800' : 'text-zinc-500')}
            >
              {m === 'board' ? 'Board' : 'Table'}
            </button>
          ))}
        </div>
        <button type="button" className={cx(primaryBtnCls, 'ml-auto')} onClick={() => setAdding(true)}>
          Add application
        </button>
      </div>
      {mode === 'board' ? (
        <Board data={data} onMove={(id, status) => save(id, { status })} onOpen={setEditing} />
      ) : (
        <AppTable data={data} onSave={save} onOpen={setEditing} />
      )}
      {editing && (
        <EditModal
          app={data.applications.find((a) => a.id === editing.id) ?? editing}
          statuses={[...data.stages, ...data.side_lane]}
          onClose={() => setEditing(null)}
          onSave={(c) => save(editing.id, c)}
          onDelete={async () => {
            await api(`/api/applications/${editing.id}`, { method: 'DELETE' })
            setEditing(null)
            load()
          }}
        />
      )}
      {adding && (
        <AddModal
          onClose={() => setAdding(false)}
          onAdd={async (body) => {
            try {
              await api('/api/applications', { method: 'POST', json: body })
              setAdding(false)
              load()
            } catch (e) {
              toast((e as Error).message, { tone: 'error' })
            }
          }}
        />
      )}
    </div>
  )
}

/* ---------- stats strip (SPEC §6.6) ---------- */

function StatsStrip({ data }: { data: ApplicationsResponse }) {
  const s = data.stats
  const active = data.stages.filter((st) => s.by_stage[st])
  return (
    <div data-testid="stats" className="flex flex-wrap items-center gap-x-6 gap-y-1 border-b border-zinc-200 bg-zinc-50 px-4 py-2 text-sm dark:border-zinc-800 dark:bg-zinc-900">
      <Stat label="Applied this week" value={s.applied_this_week} />
      <Stat label="Response rate" value={s.response_rate === null ? '—' : `${Math.round(s.response_rate * 100)}%`} />
      <Stat label="Total" value={s.total} />
      <Stat label="Easy / Other" value={`${s.easy} / ${s.other}`} />
      <span className="text-xs text-zinc-500">
        {active.map((st) => `${st} ${s.by_stage[st]}`).join(' · ')}
        {data.side_lane.some((st) => s.by_stage[st]) && ` · Closed ${data.side_lane.reduce((n, st) => n + (s.by_stage[st] ?? 0), 0)}`}
      </span>
    </div>
  )
}

function Stat({ label, value }: { label: string; value: string | number }) {
  return (
    <span>
      <span className="text-zinc-500">{label} </span>
      <strong className="tabular-nums">{value}</strong>
    </span>
  )
}

/* ---------- board ---------- */

function Board({ data, onMove, onOpen }: { data: ApplicationsResponse; onMove: (id: number, status: string) => void; onOpen: (a: Application) => void }) {
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }), useSensor(KeyboardSensor))
  const byStatus = useMemo(() => {
    const m: Record<string, Application[]> = {}
    for (const a of data.applications) (m[a.status] ??= []).push(a)
    return m
  }, [data])
  const onDragEnd = (e: DragEndEvent) => {
    const id = Number(e.active.id)
    const to = e.over?.id as string | undefined
    const app = data.applications.find((a) => a.id === id)
    if (app && to && to !== app.status) onMove(id, to)
  }
  return (
    <DndContext sensors={sensors} onDragEnd={onDragEnd}>
      <div className="flex min-h-0 flex-1 gap-3 overflow-x-auto p-4">
        {data.stages.map((st) => (
          <Column key={st} status={st} apps={byStatus[st] ?? []} onOpen={onOpen} />
        ))}
        <div className="flex w-52 shrink-0 flex-col gap-3 border-l border-dashed border-zinc-300 pl-3 dark:border-zinc-700">
          {data.side_lane.map((st) => (
            <Column key={st} status={st} apps={byStatus[st] ?? []} onOpen={onOpen} compact />
          ))}
        </div>
      </div>
    </DndContext>
  )
}

function Column({ status, apps, onOpen, compact }: { status: string; apps: Application[]; onOpen: (a: Application) => void; compact?: boolean }) {
  const { setNodeRef, isOver } = useDroppable({ id: status })
  return (
    <section
      ref={setNodeRef}
      aria-label={status}
      data-testid={`column-${status}`}
      className={cx(
        'flex flex-col rounded-lg bg-zinc-100 p-2 dark:bg-zinc-900',
        compact ? 'min-h-24' : 'min-w-44 flex-1',
        isOver && 'ring-2 ring-sky-400',
      )}
    >
      <h3 className="mb-2 flex items-center justify-between px-1 text-xs font-semibold text-zinc-600 dark:text-zinc-400">
        {status}
        <span className="font-normal">{apps.length}</span>
      </h3>
      <div className="flex flex-col gap-2 overflow-y-auto">
        {apps.map((a) => (
          <Card key={a.id} app={a} onOpen={onOpen} />
        ))}
      </div>
    </section>
  )
}

function Card({ app, onOpen }: { app: Application; onOpen: (a: Application) => void }) {
  const { attributes, listeners, setNodeRef, transform, isDragging } = useDraggable({ id: String(app.id) })
  return (
    <article
      ref={setNodeRef}
      {...listeners}
      {...attributes}
      data-testid="app-card"
      aria-label={`${app.company}: ${app.title}`}
      onClick={() => onOpen(app)}
      style={transform ? { transform: `translate(${transform.x}px, ${transform.y}px)` } : undefined}
      className={cx(
        'cursor-grab rounded-md border border-zinc-200 bg-white p-2 text-sm shadow-sm dark:border-zinc-700 dark:bg-zinc-800',
        isDragging && 'z-10 cursor-grabbing opacity-80 shadow-lg',
      )}
    >
      <div className="flex items-start justify-between gap-2">
        <span className="font-medium">{app.company}</span>
        <Chip tone={app.is_easy ? 'green' : 'zinc'}>{app.is_easy ? 'Easy' : 'Other'}</Chip>
      </div>
      <div className="truncate text-xs text-zinc-600 dark:text-zinc-400" title={app.title}>{app.title}</div>
      <div className="mt-1.5 flex flex-wrap items-center gap-1 text-[11px] text-zinc-500">
        {app.days_since_applied !== null && <span>{app.days_since_applied}d since applied</span>}
        {app.oa_days_left !== null && app.oa_days_left >= 0 && (
          <Chip tone={app.oa_days_left <= 3 ? 'red' : 'zinc'}>OA in {app.oa_days_left}d</Chip>
        )}
        {app.flags.map((f) => (
          <Chip key={f} tone={FLAG_TONE[f] ?? 'amber'}>{f}</Chip>
        ))}
      </div>
      {app.next_step && (
        <div className="mt-1 text-[11px] text-zinc-600 dark:text-zinc-400">
          Next: {app.next_step}
          {app.next_step_date && ` (${app.next_step_date})`}
        </div>
      )}
    </article>
  )
}

/* ---------- table ---------- */

const TABLE_FIELDS: { key: keyof Application; label: string; type: 'text' | 'date' | 'status' | 'bool' }[] = [
  { key: 'company', label: 'Company', type: 'text' },
  { key: 'title', label: 'Role', type: 'text' },
  { key: 'status', label: 'Status', type: 'status' },
  { key: 'date_applied', label: 'Applied', type: 'date' },
  { key: 'status_date', label: 'Status date', type: 'date' },
  { key: 'oa_deadline', label: 'OA deadline', type: 'date' },
  { key: 'next_step', label: 'Next step', type: 'text' },
  { key: 'next_step_date', label: 'Next step date', type: 'date' },
  { key: 'resume_version', label: 'Resume', type: 'text' },
  { key: 'cover_letter', label: 'Cover letter', type: 'bool' },
  { key: 'referral', label: 'Referral', type: 'text' },
  { key: 'contact', label: 'Contact', type: 'text' },
  { key: 'notes', label: 'Notes', type: 'text' },
]

function AppTable({ data, onSave, onOpen }: { data: ApplicationsResponse; onSave: (id: number, c: Partial<Application>) => void; onOpen: (a: Application) => void }) {
  const [sort, setSort] = useState<{ key: keyof Application; desc: boolean }>({ key: 'date_applied', desc: true })
  const rows = useMemo(() => {
    const r = [...data.applications]
    r.sort((a, b) => {
      const x = String(a[sort.key] ?? ''), y = String(b[sort.key] ?? '')
      return (x < y ? -1 : x > y ? 1 : 0) * (sort.desc ? -1 : 1)
    })
    return r
  }, [data, sort])
  const statuses = [...data.stages, ...data.side_lane]
  return (
    <div className="min-h-0 flex-1 overflow-auto">
      <table className="w-max min-w-full text-sm">
        <thead className="sticky top-0 bg-zinc-50 text-xs text-zinc-500 dark:bg-zinc-900">
          <tr>
            {TABLE_FIELDS.map((f) => (
              <th key={f.key} className="px-2 py-2 text-left font-medium" aria-sort={sort.key === f.key ? (sort.desc ? 'descending' : 'ascending') : 'none'}>
                <button type="button" onClick={() => setSort((s) => ({ key: f.key, desc: s.key === f.key ? !s.desc : false }))}>
                  {f.label}
                  {sort.key === f.key ? (sort.desc ? ' ↓' : ' ↑') : ''}
                </button>
              </th>
            ))}
            <th className="px-2 py-2 text-left font-medium">Flags</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {rows.map((a) => (
            <tr key={a.id} data-testid="app-row" className="border-b border-zinc-100 dark:border-zinc-900">
              {TABLE_FIELDS.map((f) => (
                <td key={f.key} className="px-1 py-1">
                  <Cell app={a} field={f} statuses={statuses} onSave={onSave} />
                </td>
              ))}
              <td className="px-2">
                <span className="flex gap-1">{a.flags.map((fl) => <Chip key={fl} tone={FLAG_TONE[fl] ?? 'amber'}>{fl}</Chip>)}</span>
              </td>
              <td className="px-2">
                <button type="button" className={btnCls} onClick={() => onOpen(a)}>History</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Cell({ app, field, statuses, onSave }: { app: Application; field: (typeof TABLE_FIELDS)[number]; statuses: string[]; onSave: (id: number, c: Partial<Application>) => void }) {
  const value = app[field.key]
  const label = `${field.label} for ${app.company}`
  if (field.type === 'status')
    return (
      <select aria-label={label} value={String(value)} onChange={(e) => onSave(app.id, { status: e.target.value })} className={cx(inputCls, 'py-0.5')}>
        {statuses.map((s) => <option key={s}>{s}</option>)}
      </select>
    )
  if (field.type === 'bool')
    return <input aria-label={label} type="checkbox" checked={!!value} onChange={(e) => onSave(app.id, { cover_letter: e.target.checked ? 1 : 0 })} />
  return (
    <input
      aria-label={label}
      type={field.type === 'date' ? 'date' : 'text'}
      defaultValue={(value as string | null) ?? ''}
      key={`${app.id}-${String(value)}`}
      onBlur={(e) => e.target.value !== ((value as string | null) ?? '') && onSave(app.id, { [field.key]: e.target.value || null })}
      className={cx(inputCls, 'py-0.5', field.type === 'date' ? 'w-36' : field.key === 'notes' ? 'w-64' : 'w-40')}
    />
  )
}

/* ---------- modals ---------- */

function EditModal({ app, statuses, onClose, onSave, onDelete }: { app: Application; statuses: string[]; onClose: () => void; onSave: (c: Partial<Application>) => void; onDelete: () => void }) {
  const [confirmDelete, setConfirmDelete] = useState(false)
  return (
    <Modal title={`${app.company}: ${app.title}`} onClose={onClose} wide>
      <div className="grid grid-cols-2 gap-3 text-sm">
        {TABLE_FIELDS.map((f) => (
          <label key={f.key} className="flex flex-col gap-1">
            <span className="text-xs text-zinc-500">{f.label}</span>
            <Cell app={app} field={f} statuses={statuses} onSave={(_, c) => onSave(c)} />
          </label>
        ))}
      </div>
      {app.url && (
        <p className="mt-3 text-sm">
          <a href={app.url} target="_blank" rel="noreferrer" className="text-sky-700 underline dark:text-sky-400">Posting link</a>
          {app.role_is_open === 0 && <span className="ml-2 text-xs text-zinc-500">(role has closed on the list)</span>}
        </p>
      )}
      <h3 className="mt-4 text-xs font-semibold text-zinc-500">Status history</h3>
      <ol data-testid="history" className="mt-1 space-y-0.5 text-sm">
        {app.history.map((e) => (
          <li key={e.id}>
            <span className="tabular-nums text-zinc-500">{new Date(e.at).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })}</span>{' '}
            {e.from_status ? `${e.from_status} → ${e.to_status}` : e.to_status}
            {e.note && <span className="text-zinc-500"> · {e.note}</span>}
          </li>
        ))}
      </ol>
      <div className="mt-4 flex justify-between">
        {confirmDelete ? (
          <span className="flex items-center gap-2 text-sm">
            Delete this application and its history?
            <button type="button" className={cx(btnCls, 'border-red-400 text-red-700')} onClick={onDelete}>Delete</button>
            <button type="button" className={btnCls} onClick={() => setConfirmDelete(false)}>Keep</button>
          </span>
        ) : (
          <button type="button" className={btnCls} onClick={() => setConfirmDelete(true)}>Delete…</button>
        )}
        <button type="button" className={primaryBtnCls} onClick={onClose}>Done</button>
      </div>
    </Modal>
  )
}

function AddModal({ onClose, onAdd }: { onClose: () => void; onAdd: (b: Record<string, string>) => void }) {
  const [f, setF] = useState({ company: '', title: '', url: '', date_applied: new Date().toISOString().slice(0, 10) })
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.value })
  return (
    <Modal title="Add an application from elsewhere" onClose={onClose}>
      <form
        className="flex flex-col gap-3 text-sm"
        onSubmit={(e) => {
          e.preventDefault()
          onAdd({ ...f, url: f.url.trim() })
        }}
      >
        <label className="flex flex-col gap-1">Company<input required value={f.company} onChange={set('company')} className={inputCls} /></label>
        <label className="flex flex-col gap-1">Role<input required value={f.title} onChange={set('title')} className={inputCls} /></label>
        <label className="flex flex-col gap-1">Link<input type="url" value={f.url} onChange={set('url')} className={inputCls} placeholder="https://…" /></label>
        <label className="flex flex-col gap-1">Date applied<input type="date" value={f.date_applied} onChange={set('date_applied')} className={inputCls} /></label>
        <div className="flex justify-end gap-2">
          <button type="button" className={btnCls} onClick={onClose}>Cancel</button>
          <button type="submit" className={primaryBtnCls}>Add</button>
        </div>
      </form>
    </Modal>
  )
}
