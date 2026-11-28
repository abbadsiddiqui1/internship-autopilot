// Page-independent helpers for the fill engine (unit-tested in core.test.ts).

export type FieldType = 'text' | 'textarea' | 'select' | 'multi_select' | 'radio' | 'checkbox' | 'file' | 'search'
export type Status = 'fill' | 'review' | 'needs_input' | 'skip' | 'pending'

/** What the extension tells the app about one field on the page. */
export interface FieldInfo {
  key: string
  label: string
  type: FieldType
  required: boolean
  options?: string[]
}

/** The app's answer for one field (POST /api/ext/plan). */
export interface FieldPlan extends FieldInfo {
  status: Status
  action: 'text' | 'select' | 'file' | 'search' | 'none'
  value?: string
  values?: string[]
  search?: string[]
  match?: string
  file?: 'resume' | 'transcript' | 'cover_letter'
  source?: string | null
  note?: string
  draft?: string
  eligibility?: boolean
}

export interface Plan {
  role: { id: string; company: string; title: string } | null
  prep_state: 'none' | 'running' | 'ready' | 'error'
  prep_error?: string | null
  resume: { variant: string; label: string; path: string; reason?: string }
  fields: FieldPlan[]
  drafts: { id: string; label: string; draft?: string | null; status?: string; required: boolean }[]
  missing: string[]
}

/** Fields the extension must never touch, whatever the form says. */
export const NEVER = /captcha|password|passwd|one[-_ ]?time|otp\b|verification[-_ ]?code|security[-_ ]?code|honeypot|beecatcher|bot[-_ ]?(trap|catcher)/i

export function cleanLabel(text: string): string {
  return text
    .replace(/\s+/g, ' ')
    .replace(/^\s*[*✱]\s*/u, '')
    .replace(/\s*\((optional|required)\)\s*$/i, '')
    .replace(/\s*[*✱]\s*$/u, '')
    .replace(/\s*[*✱]\s*$/u, '')
    .trim()
}

export function normalize(s: string): string {
  return s
    .normalize('NFKD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, ' ')
    .trim()
}

const STOP = new Set(['of', 'the', 'at', 'and', 'in', 'for', 'a', 'an'])
const tokens = (s: string) => normalize(s).split(' ').filter((w) => w && !STOP.has(w))

/**
 * Choose the option a type-to-search dropdown returned for `match` (e.g. "Austin, Texas" against
 * "Austin, Texas, United States"). Exact match first; then options containing every word of `match`
 * (as word prefixes, so "Bachelor" finds "Bachelor's Degree"); several left means it's ambiguous and
 * nothing is picked.
 */
export function pickOption(options: string[], match: string): string | null {
  const want = normalize(match)
  if (!want) return null
  const exact = options.filter((o) => normalize(o) === want)
  if (exact.length) return exact[0]
  const words = tokens(match)
  const hits = options.filter((o) => {
    const have = tokens(o)
    return words.every((w) => have.some((h) => h.startsWith(w)))
  })
  if (hits.length === 1) return hits[0]
  const leading = hits.filter((o) => normalize(o).startsWith(want))
  if (leading.length === 1) return leading[0]
  return null
}

/** The option whose label equals `value` (as the app chose it from the same option list). */
export function sameOption(options: string[], value: string): string | null {
  return options.find((o) => o === value) ?? options.find((o) => normalize(o) === normalize(value)) ?? null
}

export function counts(fields: { status: Status }[]): Record<Status, number> {
  const c: Record<Status, number> = { fill: 0, review: 0, needs_input: 0, skip: 0, pending: 0 }
  for (const f of fields) c[f.status]++
  return c
}

export function summary(fields: { status: Status }[]): string {
  const c = counts(fields)
  const parts = [`${c.fill + c.review} filled`]
  if (c.review) parts.push(`${c.review} to review`)
  if (c.needs_input) parts.push(`${c.needs_input} need you`)
  if (c.pending) parts.push(`${c.pending} drafting`)
  return parts.join(' · ')
}

/** Confirmation pages (after I submit), per system. Text checks need the form to be gone too. */
export function looksSubmitted(url: string, text: string, formPresent: boolean): boolean {
  const u = new URL(url)
  if (/greenhouse\.io$/.test(u.hostname) && /\/confirmation\/?$/.test(u.pathname)) return true
  if (/lever\.co$/.test(u.hostname) && /\/thanks\/?$/.test(u.pathname)) return true
  if (formPresent) return false
  return /thank(s| you) for (applying|your application|your interest|submitting)|application (was |has been )?(successfully )?(submitted|received|sent|complete)|we('ve| have) received your application|you('ve| have) (successfully )?applied|successfully submitted/i.test(
    text.slice(0, 20000),
  )
}

/** The site says I applied to this job before (e.g. Ashby, after I submitted it once already). */
export function saysAlreadyApplied(text: string): boolean {
  return /you('ve| have) already (applied|submitted an application)|already (applied|submitted an application) (to|for) this (job|position|role|posting)|application (for this (job|position|role) )?already exists|duplicate application/i.test(
    text.slice(0, 20000),
  )
}
