import { useEffect, useState } from 'react'
import { api, type Application, type Role } from '../api'
import { Chip, cx, useToast } from '../components/ui'
import { CATEGORY_SHORT, ago } from '../roles/filters'
import { startSession, type Session } from '../sessions/session'

interface Problem {
  kind: 'sync' | 'sync-warning' | 'blocked' | 'link'
  text: string
  company?: string
  link?: string
}
interface Digest {
  since: string
  first_visit: boolean
  headline: string
  new_roles: (Role & { passes_filters: boolean; watched: boolean })[]
  new_passing_count: number
  stale_starred: (Role & { days_left: number })[]
  oa_deadlines: Application[]
  follow_ups: Application[]
  problems: Problem[]
  ready: Role[]
  autoprep: { ready: number; waiting: number; used_today: number; max_per_day: number; limit_hit: boolean; enabled: boolean }
  prep_errors: { role_id: string; error: string }[]
  session: Session | null
}

export function TodayTab({ onApply }: { onApply: (r: Role) => void }) {
  const toast = useToast()
  const [d, setD] = useState<Digest | null>(null)
  const [showAll, setShowAll] = useState(false)
  const [showAllProblems, setShowAllProblems] = useState(false)

  useEffect(() => {
    api<Digest>('/api/today')
      .then((x) => {
        setD(x)
        api('/api/today/seen', { method: 'POST' }) // next visit starts from now
      })
      .catch((e: Error) => toast(e.message, { tone: 'error' }))
  }, [toast])

  if (!d) return <p className="p-6 text-sm text-zinc-500">Loading…</p>
  const nowSec = Date.now() / 1000
  const shown = showAll ? d.new_roles : d.new_roles.filter((r) => r.passes_filters || r.watched)
  const since = new Date(d.since).toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })

  return (
    <div className="min-h-0 flex-1 overflow-auto">
      <div className="mx-auto max-w-4xl space-y-6 p-6">
        <header>
          <h2 data-testid="today-headline" className="text-xl font-semibold">{d.headline}</h2>
          <p className="text-sm text-zinc-500">
            {d.first_visit ? 'In the last day' : `Since your last visit (${since})`}, matching your Roles filters.
          </p>
        </header>
        {d.problems.filter((p) => p.kind === 'sync').map((p) => (
          <div key={p.text} role="alert" className="rounded bg-red-50 px-3 py-2 text-sm text-red-800 dark:bg-red-950 dark:text-red-200">
            <strong>Sync stopped:</strong> {p.text}
          </div>
        ))}

        <Section title="Ready to apply" count={d.ready.length}>
          <p data-testid="autoprep-status" className={cx('mb-2 text-xs', d.autoprep.limit_hit ? 'text-amber-700 dark:text-amber-400' : 'text-zinc-500')}>
            {!d.autoprep.enabled
              ? 'Background prep is off (config.yaml prep.auto).'
              : d.autoprep.limit_hit
                ? `Today's prep budget is used (${d.autoprep.used_today}/${d.autoprep.max_per_day}): ${d.autoprep.waiting} more will be prepared tomorrow, or press Prep on a role.`
                : `Prepared in the background after each sync: ${d.autoprep.used_today}/${d.autoprep.max_per_day} today${d.autoprep.waiting ? `, ${d.autoprep.waiting} waiting` : ''}.`}
            {d.prep_errors.length > 0 && ` ${d.prep_errors.length} couldn't be prepared (open them to see why).`}
          </p>
          {d.ready.length === 0 ? (
            <Empty>Nothing prepared yet. New roles matching your filters are prepared after each sync.</Empty>
          ) : (
            <>
              <button
                type="button"
                data-testid="start-session"
                className="mb-2 rounded bg-sky-700 px-3 py-1.5 text-sm text-white hover:bg-sky-800"
                onClick={async () => {
                  try {
                    const s = await startSession(d.ready.map((r) => r.id))
                    toast(`Opened ${s.current?.company}: the extension fills the form; you review and submit`)
                  } catch (e) {
                    toast((e as Error).message, { tone: 'error' })
                  }
                }}
              >
                Start session ({d.ready.length})
              </button>
              <ul data-testid="today-ready" className="divide-y divide-zinc-100 dark:divide-zinc-900">
                {d.ready.slice(0, 15).map((r) => (
                  <li key={r.id} className="flex items-center gap-3 py-1.5 text-sm">
                    <Chip tone={r.tier === 'Easy apply' ? 'green' : 'zinc'}>{r.system}</Chip>
                    <span className="min-w-0 flex-1 truncate"><strong>{r.company}</strong> · {r.title}</span>
                    <span className="text-xs text-zinc-500">{ago(r.date_posted, nowSec)}</span>
                    <button type="button" className="rounded bg-zinc-900 px-2 py-0.5 text-xs text-white dark:bg-zinc-100 dark:text-zinc-900" onClick={() => onApply(r)}>
                      Apply
                    </button>
                  </li>
                ))}
              </ul>
            </>
          )}
        </Section>

        <Section title="New roles" count={shown.length}>
          {d.new_roles.length > d.new_passing_count && (
            <button type="button" className="mb-2 text-xs text-sky-700 underline dark:text-sky-400" onClick={() => setShowAll(!showAll)}>
              {showAll ? 'Only roles matching my filters' : `Show all ${d.new_roles.length} new roles`}
            </button>
          )}
          {shown.length === 0 ? (
            <Empty>No new roles yet.</Empty>
          ) : (
            <ul data-testid="today-new" className="divide-y divide-zinc-100 dark:divide-zinc-900">
              {shown.map((r) => (
                <li key={r.id} className="flex items-center gap-3 py-1.5 text-sm">
                  <Chip tone={r.tier === 'Easy apply' ? 'green' : 'zinc'}>{r.system}</Chip>
                  <span className="min-w-0 flex-1 truncate">
                    <strong>{r.company}</strong> · {r.title}
                    <span className="text-zinc-500"> · {r.locations.slice(0, 2).join(' · ')} · {CATEGORY_SHORT[r.category] ?? r.category}</span>
                  </span>
                  {r.watched && <Chip tone="violet">Watched</Chip>}
                  <span className="text-xs text-zinc-500">{ago(r.date_posted, nowSec)}</span>
                  <button type="button" className="rounded bg-zinc-900 px-2 py-0.5 text-xs text-white dark:bg-zinc-100 dark:text-zinc-900" onClick={() => onApply(r)}>
                    Apply
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Section>

        {d.problems.length > 0 && (
          <Section title="Needs you" count={d.problems.length}>
            <ul className="space-y-1 text-sm">
              {(showAllProblems ? d.problems : d.problems.slice(0, 6)).map((p, i) => (
                <li key={i} className={cx('rounded px-2 py-1', p.kind === 'sync' ? 'bg-red-50 text-red-800 dark:bg-red-950 dark:text-red-200' : '')}>
                  {p.kind === 'sync' && <strong>Sync stopped: </strong>}
                  {p.kind === 'blocked' && <Chip tone="amber">Check by hand</Chip>}{' '}
                  {p.company && <strong>{p.company}: </strong>}
                  {p.kind === 'blocked' ? (
                    <>
                      this site blocks automated checks.{' '}
                      {p.link && <a href={p.link} target="_blank" rel="noreferrer" className="text-sky-700 underline dark:text-sky-400">Open it</a>}
                    </>
                  ) : (
                    <span className="text-zinc-700 dark:text-zinc-300">{p.kind === 'link' ? p.text.split('. Tried:')[0] : p.text}</span>
                  )}
                </li>
              ))}
            </ul>
            {d.problems.length > 6 && (
              <button type="button" className="mt-1 text-xs text-sky-700 underline dark:text-sky-400" onClick={() => setShowAllProblems(!showAllProblems)}>
                {showAllProblems ? 'Show fewer' : `Show all ${d.problems.length}`}
              </button>
            )}
            <p className="mt-2 text-xs text-zinc-500">Link problems are listed here once; they stay visible in the Companies tab.</p>
          </Section>
        )}

        <Section title="Starred roles about to go stale" count={d.stale_starred.length}>
          {d.stale_starred.length === 0 ? (
            <Empty>None. Roles drop off the list 2 months after posting.</Empty>
          ) : (
            <ul className="space-y-1 text-sm">
              {d.stale_starred.map((r) => (
                <li key={r.id}>
                  <strong>{r.company}</strong> · {r.title} <Chip tone="red">{r.days_left} days left</Chip>
                </li>
              ))}
            </ul>
          )}
        </Section>

        <div className="grid gap-6 md:grid-cols-2">
          <Section title="OA deadlines" count={d.oa_deadlines.length}>
            {d.oa_deadlines.length === 0 ? <Empty>No OAs due this week.</Empty> : (
              <ul className="space-y-1 text-sm">
                {d.oa_deadlines.map((a) => (
                  <li key={a.id}>
                    <strong>{a.company}</strong> · {a.title}{' '}
                    <Chip tone={a.oa_days_left! <= 3 ? 'red' : 'amber'}>{a.oa_days_left === 0 ? 'due today' : `due in ${a.oa_days_left}d`}</Chip>
                  </li>
                ))}
              </ul>
            )}
          </Section>
          <Section title="Follow-ups due" count={d.follow_ups.length}>
            {d.follow_ups.length === 0 ? <Empty>Nothing to chase.</Empty> : (
              <ul className="space-y-1 text-sm">
                {d.follow_ups.map((a) => (
                  <li key={a.id}>
                    <strong>{a.company}</strong> · {a.title} {a.flags.map((f) => <Chip key={f} tone="amber">{f}</Chip>)}
                  </li>
                ))}
              </ul>
            )}
          </Section>
        </div>
      </div>
    </div>
  )
}

function Section({ title, count, children }: { title: string; count: number; children: React.ReactNode }) {
  return (
    <section aria-label={title}>
      <h3 className="mb-2 text-sm font-semibold">
        {title} <span className="font-normal text-zinc-500">{count}</span>
      </h3>
      {children}
    </section>
  )
}

function Empty({ children }: { children: React.ReactNode }) {
  return <p className="text-sm text-zinc-500">{children}</p>
}
