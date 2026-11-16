import { useCallback, useEffect, useState } from 'react'
import { ApiError, api, type Role } from '../api'
import { Chip, btnCls, cx, inputCls, primaryBtnCls, useToast } from '../components/ui'

interface Fact {
  fact: string
  source: string
}
interface Answer {
  id: string
  label: string
  required: boolean
  type: string
  options: string[]
  section: string
  kind: 'standard' | 'choice' | 'known' | 'new'
  value?: string
  source?: string | null
  eligibility?: boolean
  draft?: string | null
  status?: string
  review?: boolean
  limit?: number
  chars?: number
  used_facts?: Fact[]
  used_answer_key?: string | null
  similar?: { ratio: number; company: string; question: string } | null
}
interface Prep {
  role_id: string
  company: string
  title: string
  url: string
  source: string
  note: string
  created_at: string
  model: string | null
  facts: Fact[]
  answers: Answer[]
  resume_bullets: string[]
  missing_keywords: string[]
  missing: string[]
  resume?: { variant: string; label: string; path: string }
}

const NEEDS = /\[NEEDS YOUR INPUT: [^\]]+\]/g

export function PrepPanel() {
  const toast = useToast()
  const [role, setRole] = useState<Role | null>(null)
  const [prep, setPrep] = useState<Prep | null>(null)
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState('')
  const [notFound, setNotFound] = useState(false)

  const load = useCallback(async (r: Role, openOnlyIfExists: boolean) => {
    try {
      const p = await api<Prep>(`/api/prep/${r.id}`)
      setRole(r)
      setPrep(p)
      setNotFound(false)
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) {
        if (openOnlyIfExists) return
        setRole(r)
        setPrep(null)
        setNotFound(true)
      } else toast((e as Error).message, { tone: 'error' })
    }
  }, [toast])

  useEffect(() => {
    const onPrep = (e: Event) => load((e as CustomEvent<Role>).detail, false)
    const onApply = (e: Event) => load((e as CustomEvent<Role>).detail, true) // Apply opens the panel if prep exists
    window.addEventListener('open-prep', onPrep)
    window.addEventListener('apply-opened', onApply)
    return () => {
      window.removeEventListener('open-prep', onPrep)
      window.removeEventListener('apply-opened', onApply)
    }
  }, [load])

  const generate = async () => {
    if (!role) return
    setBusy(true)
    try {
      setPrep(await api<Prep>(`/api/prep/${role.id}`, { method: 'POST', json: { note } }))
      setNotFound(false)
    } catch (e) {
      toast(`Prep failed: ${(e as Error).message}`, { tone: 'error' })
    } finally {
      setBusy(false)
    }
  }

  const copy = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text)
      toast('Copied')
    } catch {
      toast("Couldn't copy; select the text instead", { tone: 'error' })
    }
  }

  if (!role) return null
  const close = () => {
    setRole(null)
    setPrep(null)
  }
  const free = prep?.answers.filter((a) => a.kind === 'known' || a.kind === 'new') ?? []
  const fields = prep?.answers.filter((a) => a.kind === 'standard' || a.kind === 'choice') ?? []

  return (
    <aside role="complementary" aria-label="Prep panel" className="fixed inset-y-0 right-0 z-30 flex w-full max-w-xl flex-col border-l border-zinc-200 bg-white shadow-2xl dark:border-zinc-800 dark:bg-zinc-950">
      <header className="flex items-start gap-3 border-b border-zinc-200 p-4 dark:border-zinc-800">
        <div className="min-w-0 flex-1">
          <h2 className="truncate font-semibold">{role.company}</h2>
          <p className="truncate text-sm text-zinc-600 dark:text-zinc-400">{role.title}</p>
          {prep && (
            <p className="text-xs text-zinc-500">
              {prep.source === 'checklist' ? 'Standard checklist' : `${prep.source} form`} · prepared {new Date(prep.created_at).toLocaleString()}
              {prep.model ? ` · ${prep.model}` : ' · no drafts (no API key)'}
            </p>
          )}
        </div>
        <button type="button" aria-label="Close prep" className="text-xl leading-none text-zinc-500" onClick={close}>×</button>
      </header>

      <div className="min-h-0 flex-1 space-y-5 overflow-y-auto p-4 text-sm">
        {notFound && !busy && <p>No prep yet for this role.</p>}
        {busy && <p className="text-zinc-500">Reading the form and drafting answers… this can take a minute.</p>}
        {role && <ResumePick roleId={role.id} />}
        {prep?.note && <p className="rounded bg-amber-50 px-2 py-1 text-xs text-amber-900 dark:bg-amber-950 dark:text-amber-200">{prep.note}</p>}
        {prep && prep.missing.length > 0 && (
          <div className="rounded border border-amber-300 bg-amber-50 p-2 text-xs dark:border-amber-800 dark:bg-amber-950">
            <strong>Needs your input:</strong> {prep.missing.join('; ')}
          </div>
        )}

        {free.length > 0 && (
          <section aria-label="Drafted answers">
            <h3 className="mb-2 font-semibold">Questions to answer</h3>
            <ul className="space-y-4">
              {free.map((a) => (
                <li key={a.id} data-testid="draft">
                  <div className="flex items-start gap-2">
                    <span className="flex-1 font-medium">{a.label}{a.required && <span className="text-red-600"> *</span>}</span>
                    {a.review && <Chip tone="amber">REVIEW</Chip>}
                    <Chip>{a.kind === 'known' ? 'from saved answer' : 'new'}</Chip>
                  </div>
                  {a.draft ? (
                    <>
                      <p className="mt-1 whitespace-pre-wrap rounded bg-zinc-50 p-2 dark:bg-zinc-900">
                        {highlight(a.draft)}
                      </p>
                      <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-zinc-500">
                        <button type="button" className={btnCls} onClick={() => copy(a.draft!)}>Copy</button>
                        <span>{a.chars}/{a.limit} characters</span>
                        {a.used_answer_key && <span>· tailored from your “{a.used_answer_key.replace(/_/g, ' ')}”</span>}
                        {a.similar && (
                          <Chip tone="red" title={a.similar.question}>{Math.round(a.similar.ratio * 100)}% like your {a.similar.company} answer</Chip>
                        )}
                      </div>
                      {a.used_facts && a.used_facts.length > 0 && (
                        <ul className="mt-1 list-disc pl-5 text-xs text-zinc-500">
                          {a.used_facts.map((f) => (
                            <li key={f.fact}>{f.fact} <a href={f.source} target="_blank" rel="noreferrer" className="underline">source</a></li>
                          ))}
                        </ul>
                      )}
                    </>
                  ) : (
                    <p className="mt-1 text-xs text-zinc-500">{a.status}</p>
                  )}
                </li>
              ))}
            </ul>
          </section>
        )}

        {fields.length > 0 && (
          <section aria-label="Form fields">
            <h3 className="mb-2 font-semibold">Form fields (copied from your profile)</h3>
            <table className="w-full text-xs">
              <tbody>
                {fields.map((a) => (
                  <tr key={a.id} className="border-t border-zinc-100 align-top dark:border-zinc-900">
                    <td className="w-2/5 py-1 pr-2 text-zinc-600 dark:text-zinc-400">
                      {a.label.length > 90 ? a.label.slice(0, 88) + '…' : a.label}
                      {a.required && <span className="text-red-600"> *</span>}
                      {a.eligibility && <Chip tone="violet">eligibility</Chip>}
                    </td>
                    <td className="py-1">{highlight(a.value ?? '')}</td>
                    <td className="py-1 pl-1">
                      {a.value && !a.value.startsWith('[NEEDS') && (
                        <button type="button" aria-label={`Copy ${a.label}`} className="text-zinc-400 hover:text-zinc-800" onClick={() => copy(a.value!)}>⧉</button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        )}

        {prep && prep.facts.length > 0 && (
          <section aria-label="Company facts">
            <h3 className="mb-1 font-semibold">Company facts used for tailoring</h3>
            <ul className="list-disc space-y-0.5 pl-5 text-xs">
              {prep.facts.map((f) => <li key={f.fact}>{f.fact} <a href={f.source} target="_blank" rel="noreferrer" className="text-zinc-500 underline">source</a></li>)}
            </ul>
          </section>
        )}
        {prep && prep.resume_bullets.length > 0 && (
          <section aria-label="Resume bullets">
            <h3 className="mb-1 font-semibold">Resume bullets to lead with (your words, reordered)</h3>
            <ol className="list-decimal space-y-0.5 pl-5 text-xs">{prep.resume_bullets.map((b) => <li key={b}>{b}</li>)}</ol>
          </section>
        )}
        {prep && prep.missing_keywords.length > 0 && (
          <section aria-label="Missing keywords">
            <h3 className="mb-1 font-semibold">Keywords in the posting that aren't in your profile</h3>
            <div className="flex flex-wrap gap-1">{prep.missing_keywords.map((k) => <Chip key={k}>{k}</Chip>)}</div>
          </section>
        )}
      </div>

      <footer className="flex items-center gap-2 border-t border-zinc-200 p-3 dark:border-zinc-800">
        <input aria-label="Note for regenerate" placeholder="Optional note, e.g. “mention my robotics project”" value={note}
          onChange={(e) => setNote(e.target.value)} className={cx(inputCls, 'flex-1')} />
        <button type="button" className={primaryBtnCls} disabled={busy} onClick={generate}>
          {prep ? 'Regenerate' : 'Generate prep'}
        </button>
      </footer>
    </aside>
  )
}

function highlight(text: string) {
  const parts = text.split(NEEDS)
  const marks = text.match(NEEDS) ?? []
  return parts.flatMap((p, i) => [
    <span key={`t${i}`}>{p}</span>,
    marks[i] ? <mark key={`m${i}`} className="rounded bg-amber-200 px-0.5 text-amber-950">{marks[i]}</mark> : null,
  ])
}

interface ResumeChoice {
  variant: string
  label: string
  path: string
  reason: string
  override: string | null
  options: { variant: string; label: string; uploaded: boolean }[]
}

/** Which resume this role gets and why; I can switch it for this role (the extension uploads my choice). */
function ResumePick({ roleId }: { roleId: string }) {
  const toast = useToast()
  const [c, setC] = useState<ResumeChoice | null>(null)
  useEffect(() => {
    setC(null)
    api<ResumeChoice>(`/api/roles/${encodeURIComponent(roleId)}/resume`).then(setC).catch(() => {})
  }, [roleId])
  if (!c) return null
  const change = async (variant: string) => {
    try {
      await api(`/api/roles/${encodeURIComponent(roleId)}/state`, { method: 'PATCH', json: { resume_variant: variant || null } })
      setC(await api<ResumeChoice>(`/api/roles/${encodeURIComponent(roleId)}/resume`))
    } catch (e) {
      toast((e as Error).message, { tone: 'error' })
    }
  }
  return (
    <div data-testid="prep-resume" className="text-xs">
      <p>
        <strong>Send:</strong> {c.path ? c.label : `${c.label}: none uploaded yet (Profile → Documents)`}
        <span className="text-zinc-500"> because {c.reason}</span>
      </p>
      <label className="mt-1 flex items-center gap-2">
        <span className="text-zinc-500">Use instead:</span>
        <select aria-label="Resume for this role" value={c.override ?? ''} onChange={(e) => change(e.target.value)} className={inputCls}>
          <option value="">Automatic</option>
          {c.options.map((o) => (
            <option key={o.variant} value={o.variant} disabled={!o.uploaded}>{o.label}{o.uploaded ? '' : ' (not uploaded)'}</option>
          ))}
        </select>
      </label>
    </div>
  )
}
