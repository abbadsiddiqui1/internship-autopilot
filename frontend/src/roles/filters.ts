import type { Role } from '../api'

export const CATEGORIES = [
  'Software Engineering',
  'Data Science, AI & Machine Learning',
  'Product Management',
  'Quantitative Finance',
  'Hardware Engineering',
] as const

export const CATEGORY_SHORT: Record<string, string> = {
  'Software Engineering': 'Software',
  'Data Science, AI & Machine Learning': 'Data / AI / ML',
  'Product Management': 'Product',
  'Quantitative Finance': 'Quant',
  'Hardware Engineering': 'Hardware',
}

export const SPONSORSHIP = [
  { value: '', label: 'Any sponsorship' },
  { value: 'not-specified', label: 'Not specified' },
  { value: 'Offers Sponsorship', label: 'Offers sponsorship' },
  { value: 'Does Not Offer Sponsorship', label: 'No sponsorship' },
  { value: 'U.S. Citizenship is Required', label: 'U.S. citizenship required' },
]

export type View = 'open' | 'skipped' | 'closed'

export interface Filters {
  q: string
  categories: string[]
  location: string
  remote: boolean
  usOnly: boolean
  degree: 'bachelors' | 'any'
  postedWithin: number | null
  sponsorship: string
  hideApplied: boolean
  hideSkipped: boolean
  onlyNew: boolean
  view: View
}

export const DEFAULT_FILTERS: Filters = {
  q: '',
  categories: [],
  location: '',
  remote: false,
  usOnly: true,
  degree: 'bachelors',
  postedWithin: null,
  sponsorship: '',
  hideApplied: false,
  hideSkipped: true,
  onlyNew: false,
  view: 'open',
}

/** Same rules as roles.matches() in the backend. */
export function matches(r: Role, f: Filters, nowSec: number): boolean {
  if (f.view === 'closed') {
    if (r.is_open) return false
  } else if (!r.is_open) return false
  if (f.view === 'skipped' && !r.skipped) return false
  if (f.view === 'open' && f.hideSkipped && r.skipped) return false
  if (f.usOnly && !r.in_us) return false
  if (f.categories.length && !f.categories.includes(r.category)) return false
  if (f.q.trim()) {
    const hay = [r.company, r.title, ...r.locations].join(' ').toLowerCase()
    if (!f.q.toLowerCase().split(/\s+/).filter(Boolean).every((w) => hay.includes(w))) return false
  }
  if (f.location.trim() || f.remote) {
    const locs = r.locations.map((l) => l.toLowerCase())
    const locOk = !!f.location.trim() && locs.some((l) => l.includes(f.location.trim().toLowerCase()))
    const remoteOk = f.remote && locs.some((l) => l.includes('remote'))
    if (!locOk && !remoteOk) return false
  }
  if (f.degree === 'bachelors' && r.degrees.length && !r.degrees.includes("Bachelor's")) return false
  if (f.postedWithin && nowSec - r.date_posted > f.postedWithin * 86400) return false
  if (f.sponsorship) {
    const value = f.sponsorship === 'not-specified' ? 'Other' : f.sponsorship
    if (r.sponsorship !== value) return false
  }
  if (f.hideApplied && r.application_id !== null) return false
  if (f.onlyNew && !r.is_new) return false
  return true
}

export function ago(unixSec: number, nowSec: number): string {
  const days = Math.floor((nowSec - unixSec) / 86400)
  if (days <= 0) return 'today'
  if (days < 60) return `${days}d ago`
  return `${Math.floor(days / 30)}mo ago`
}
