import { useEffect, useState } from 'react'
import { api } from '../api'
import { Chip, btnCls, cx, inputCls, primaryBtnCls, useToast } from '../components/ui'
import { ResumesCard } from './ResumesCard'

type Json = null | boolean | number | string | Json[] | { [k: string]: Json }
type Obj = { [k: string]: Json }

interface ProfileResponse {
  profile: Obj
  answers: Obj
  missing: { path: string; label: string; file: string }[]
  llm_available: boolean
}

const SECTION_TITLES: Record<string, string> = {
  contact: 'Contact',
  education: 'Education',
  eligibility: 'Eligibility (copied into forms exactly, never drafted)',
  documents: 'Documents',
  current_company: 'Current company',
  experience: 'Experience (same facts as your resume)',
  projects: 'Projects',
  skills: 'Skills',
  preferences: 'Preferences some forms ask',
  eeo: 'Voluntary EEO (blank = “Decline to answer”)',
  test_scores: 'Test scores',
}
const FIELD_HELP: Record<string, string> = {
  section: 'Resume heading (blank = Work Experience; e.g. Leadership)',
  tech: 'Technologies (shown after the name)',
  other: 'Other schools on your resume (one per line: School | detail | date)',
  college: 'College within the school (shown on your resume)',
}
const ITEM_FIELDS: Record<string, string[]> = {
  experience: ['company', 'title', 'location', 'start', 'end', 'section', 'bullets', 'in_resumes'],
  projects: ['name', 'role', 'dates', 'link', 'tech', 'bullets', 'in_resumes'],
}
const ANSWER_HELP: Record<string, string> = {
  why_company: 'What you care about in a company and why (raw notes; rewritten for each company)',
  not_on_resume: 'Something not on your resume',
  proudest_project: 'Your proudest project',
  what_makes_me_unique: 'What makes you unique',
  how_heard: 'How you usually hear about roles',
}
const BOOL_FIELDS = /authorized|sponsorship|age_18|relocate|onsite_ok/

const VARIANTS: [string, string][] = [
  ['software', 'SWE'], ['ai_ml', 'AI / ML'], ['product', 'Product / TPM'], ['security', 'Security & Identity'],
  ['platform', 'Platform Engineering'], ['fintech', 'Fintech / Banks'],
]
const DOCS: [string, string][] = [
  ['resume', 'Default resume'],
  ...VARIANTS.map(([k, n]): [string, string] => [`resume_${k}`, `${n} resume`]),
  ['transcript', 'Transcript'],
  ['cover_letter', 'Cover letter'],
]

const label = (k: string) => k.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase())

export function ProfileTab() {
  const toast = useToast()
  const [data, setData] = useState<ProfileResponse | null>(null)
  const [prof, setProf] = useState<Obj>({})
  const [ans, setAns] = useState<Obj>({})
  const [dirty, setDirty] = useState(false)
  const [rev, setRev] = useState(0) // bumps on every load so the resumes card re-reads the saved profile

  const load = (d: ProfileResponse) => {
    setRev((r) => r + 1)
    setData(d)
    setProf(d.profile)
    setAns(d.answers)
    setDirty(false)
  }
  useEffect(() => {
    api<ProfileResponse>('/api/profile').then(load).catch((e: Error) => toast(e.message, { tone: 'error' }))
  }, [toast])

  const save = async () => {
    try {
      await api('/api/profile', { method: 'PUT', json: { profile: prof } })
      load(await api<ProfileResponse>('/api/answers', { method: 'PUT', json: { answers: ans } }))
      toast('Saved to profile/profile.yaml and profile/answers.yaml')
    } catch (e) {
      toast(`Couldn't save: ${(e as Error).message}`, { tone: 'error' })
    }
  }

  const upload = async (kind: string, file: File) => {
    try {
      const d = await api<ProfileResponse & { path: string }>(`/api/profile/upload/${kind}`, {
        method: 'POST',
        body: file,
        headers: { 'Content-Type': 'application/pdf' },
      })
      load(d)
      toast(`Uploaded ${d.path}`)
    } catch (e) {
      toast((e as Error).message, { tone: 'error' })
    }
  }

  if (!data) return <p className="p-6 text-sm text-zinc-500">Loading…</p>
  const setSection = (k: string, v: Json) => {
    setProf((p) => ({ ...p, [k]: v }))
    setDirty(true)
  }

  return (
    <div className="min-h-0 flex-1 overflow-auto">
      <div className="sticky top-0 z-10 flex items-center gap-3 border-b border-zinc-200 bg-white px-6 py-2 dark:border-zinc-800 dark:bg-zinc-950">
        <span className="text-sm text-zinc-500">Stored only on this Mac, in profile/ (never committed).</span>
        {!data.llm_available && <Chip tone="amber">No ANTHROPIC_API_KEY in .env: prep copies fields but can't draft</Chip>}
        <button type="button" className={cx(primaryBtnCls, 'ml-auto')} disabled={!dirty} onClick={save}>
          {dirty ? 'Save' : 'Saved'}
        </button>
      </div>
      <div className="mx-auto grid max-w-6xl gap-8 p-6 lg:grid-cols-[1fr_280px]">
        <div className="space-y-8">
          <ExtensionCard />
          <ResumesCard rev={rev} dirty={dirty} onProfileChanged={() => api<ProfileResponse>('/api/profile').then(load).catch(() => {})} />
          {Object.keys(SECTION_TITLES).map((k) => (
            <section key={k} aria-label={SECTION_TITLES[k]}>
              <h2 className="mb-2 text-sm font-semibold">{SECTION_TITLES[k]}</h2>
              {k === 'documents' ? (
                <div className="space-y-2 text-sm">
                  <p className="text-xs text-zinc-500">
                    Each role gets the resume that fits it best: the job title first (security, platform/infra, product/TPM,
                    AI/ML), then the company (banks, trading firms, fintech), then the list's category, else SWE. Missing types
                    fall back to the next best. You can switch it for any one role in its prep panel.
                  </p>
                  {DOCS.map(([d, name]) => {
                    const docs = (prof.documents as Obj) ?? {}
                    const v = (d.startsWith('resume_') ? ((docs.resumes as Obj) ?? {})[d.slice(7)] : docs[d]) as string
                    return (
                      <label key={d} className="flex items-center gap-3">
                        <span className="w-36">{name}</span>
                        {v ? <Chip tone="green">{v}</Chip> : <Chip>none</Chip>}
                        <input aria-label={`Upload ${d}`} type="file" accept="application/pdf" className="text-xs"
                          onChange={(e) => e.target.files?.[0] && upload(d, e.target.files[0])} />
                      </label>
                    )
                  })}
                </div>
              ) : ITEM_FIELDS[k] ? (
                <ItemList items={(prof[k] as Obj[]) ?? []} fields={ITEM_FIELDS[k]} name={k} onChange={(v) => setSection(k, v)} />
              ) : typeof prof[k] === 'object' && prof[k] !== null && !Array.isArray(prof[k]) ? (
                <Fields obj={prof[k] as Obj} section={k} onChange={(v) => setSection(k, v)} />
              ) : (
                <input aria-label={label(k)} value={(prof[k] as string) ?? ''} onChange={(e) => setSection(k, e.target.value)} className={cx(inputCls, 'w-full')} />
              )}
            </section>
          ))}
          <section aria-label="Saved answers">
            <h2 className="mb-1 text-sm font-semibold">Short answers (answers.yaml)</h2>
            <p className="mb-2 text-xs text-zinc-500">Raw material in your own words. Prep tailors a fresh answer for each company and question; these are never pasted as-is.</p>
            {Object.keys(ANSWER_HELP).map((k) => (
              <label key={k} className="mb-3 block text-sm">
                <span className="text-xs text-zinc-600 dark:text-zinc-400">{ANSWER_HELP[k]}</span>
                <textarea aria-label={ANSWER_HELP[k]} rows={k === 'how_heard' ? 1 : 4} value={(ans[k] as string) ?? ''}
                  onChange={(e) => { setAns((a) => ({ ...a, [k]: e.target.value })); setDirty(true) }}
                  className={cx(inputCls, 'mt-1 w-full')} />
              </label>
            ))}
          </section>
        </div>
        <aside className="lg:sticky lg:top-16 lg:self-start">
          <h2 className="mb-2 text-sm font-semibold">Fields most forms ask</h2>
          {data.missing.length === 0 ? (
            <p className="text-sm text-emerald-700">All filled in.</p>
          ) : (
            <ul data-testid="checklist" className="space-y-1 text-sm">
              {data.missing.map((m) => (
                <li key={m.path} className="flex items-center gap-2">
                  <span className="h-3 w-3 rounded-full border border-zinc-400" /> {m.label}
                  {m.file === 'answers' && <span className="text-xs text-zinc-500">(answer)</span>}
                </li>
              ))}
            </ul>
          )}
        </aside>
      </div>
    </div>
  )
}

function Fields({ obj, section, onChange }: { obj: Obj; section: string; onChange: (v: Obj) => void }) {
  return (
    <div className="grid gap-x-4 gap-y-2 sm:grid-cols-2">
      {Object.entries(obj).map(([k, v]) => {
        const id = `${section}.${k}`
        const set = (x: Json) => onChange({ ...obj, [k]: x })
        let input
        if (BOOL_FIELDS.test(k) || typeof v === 'boolean') {
          input = (
            <select id={id} value={v === true ? 'yes' : v === false ? 'no' : ''} onChange={(e) => set(e.target.value === 'yes' ? true : e.target.value === 'no' ? false : null)} className={inputCls}>
              <option value="">—</option>
              <option value="yes">Yes</option>
              <option value="no">No</option>
            </select>
          )
        } else if (Array.isArray(v)) {
          input = (
            <textarea id={id} rows={2} placeholder="One per line" value={(v as string[]).join('\n')}
              onChange={(e) => set(e.target.value.split('\n').map((x) => x.trimEnd()).filter((x, i, a) => x || i < a.length - 1))}
              className={inputCls} />
          )
        } else {
          input = <input id={id} value={v === null ? '' : String(v)} onChange={(e) => set(e.target.value)} className={inputCls} />
        }
        return (
          <label key={k} htmlFor={id} className="flex flex-col gap-1 text-sm">
            <span className="text-xs text-zinc-600 dark:text-zinc-400">{FIELD_HELP[k] ?? label(k)}</span>
            {input}
          </label>
        )
      })}
    </div>
  )
}

function ItemList({ items, fields, name, onChange }: { items: Obj[]; fields: string[]; name: string; onChange: (v: Obj[]) => void }) {
  const set = (i: number, k: string, v: Json) => onChange(items.map((it, j) => (j === i ? { ...it, [k]: v } : it)))
  return (
    <div className="space-y-3">
      {items.map((it, i) => (
        <div key={i} className="rounded-lg border border-zinc-200 p-3 dark:border-zinc-800">
          <div className="grid gap-2 sm:grid-cols-2">
            {fields.map((f) => (
              <label key={f} className={cx('flex flex-col gap-1 text-sm', (f === 'bullets' || f === 'in_resumes') && 'sm:col-span-2')}>
                <span className="text-xs text-zinc-600 dark:text-zinc-400">{f === 'bullets' ? 'Bullets (one per line, exactly as on your resume)' : f === 'in_resumes' ? 'On which resumes (none checked = all)' : FIELD_HELP[f] ?? label(f)}</span>
                {f === 'in_resumes' ? (
                  <span className="flex flex-wrap gap-3 text-xs">
                    {VARIANTS.map(([k, n]) => {
                      const on = ((it[f] as string[]) ?? []).includes(k)
                      return (
                        <label key={k} className="flex items-center gap-1">
                          <input type="checkbox" checked={on} onChange={() => set(i, f, on ? ((it[f] as string[]) ?? []).filter((x) => x !== k) : [...((it[f] as string[]) ?? []), k])} />
                          {n}
                        </label>
                      )
                    })}
                  </span>
                ) : f === 'bullets' ? (
                  <textarea rows={4} value={((it[f] as string[]) ?? []).join('\n')} onChange={(e) => set(i, f, e.target.value.split('\n'))} className={inputCls} />
                ) : (
                  <input value={(it[f] as string) ?? ''} onChange={(e) => set(i, f, e.target.value)} className={inputCls} />
                )}
              </label>
            ))}
          </div>
          <button type="button" className={cx(btnCls, 'mt-2')} onClick={() => onChange(items.filter((_, j) => j !== i))}>Remove</button>
        </div>
      ))}
      <button type="button" className={btnCls} onClick={() => onChange([...items, Object.fromEntries(fields.map((f) => [f, f === 'bullets' || f === 'in_resumes' ? [] : '']))])}>
        Add {name === 'experience' ? 'experience' : 'project'}
      </button>
    </div>
  )
}

function ExtensionCard() {
  const toast = useToast()
  const [pair, setPair] = useState<{ code: string; minutes: number; extension_id: string } | null>(null)
  const [workday, setWorkday] = useState<{ host: string; tenant: string; company: string | null; last_seen: string }[]>([])
  useEffect(() => {
    api<{ accounts: typeof workday }>('/api/workday-accounts').then((r) => setWorkday(r.accounts)).catch(() => {})
  }, [])
  const getCode = async () => {
    try {
      setPair(await api('/api/ext/pairing-code'))
    } catch (e) {
      toast((e as Error).message, { tone: 'error' })
    }
  }
  return (
    <section aria-label="Chrome extension" className="rounded-lg border border-zinc-200 p-4 text-sm dark:border-zinc-800">
      <h2 className="mb-1 font-semibold">Autopilot Fill (Chrome extension)</h2>
      <p className="text-zinc-600 dark:text-zinc-400">
        Fills application forms from this profile and your prep. It never clicks Submit or Next: you review and submit.
      </p>
      <ol className="mt-2 list-decimal space-y-0.5 pl-5 text-xs text-zinc-600 dark:text-zinc-400">
        <li>In Chrome open <code>chrome://extensions</code>, turn on Developer mode, click <strong>Load unpacked</strong> and pick <code>internship-autopilot/extension/dist</code>.</li>
        <li>Pin it, open its setup page, and enter the code below.</li>
      </ol>
      <div className="mt-2 flex items-center gap-3">
        <button type="button" className={btnCls} onClick={getCode}>{pair ? 'New code' : 'Show pairing code'}</button>
        {pair && (
          <span data-testid="pairing-code" className="font-mono text-lg tracking-widest">
            {pair.code.slice(0, 4)}-{pair.code.slice(4)}
          </span>
        )}
        {pair && <span className="text-xs text-zinc-500">works once, for {pair.minutes} minutes</span>}
      </div>
      <div className="mt-3 text-xs">
        <strong>Workday sites you've signed in to</strong>{' '}
        <span className="text-zinc-500">(each company is a separate account; names only, never passwords)</span>
        {workday.length === 0 ? (
          <p className="text-zinc-500">None yet.</p>
        ) : (
          <ul data-testid="workday-accounts" className="mt-1 list-disc pl-5">
            {workday.map((a) => (
              <li key={a.host + a.tenant}>{a.company ?? a.tenant} <span className="text-zinc-500">({a.host})</span></li>
            ))}
          </ul>
        )}
      </div>
    </section>
  )
}
