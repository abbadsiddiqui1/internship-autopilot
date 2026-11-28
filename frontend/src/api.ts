export type Tier = 'Easy apply' | 'Everything else'

export interface Role {
  id: string
  company: string
  title: string
  category: string
  locations: string[]
  terms: string[]
  degrees: string[]
  sponsorship: string
  url: string
  apply_url?: string | null // where Apply opens, when it isn't url (a site the extension can't fill)
  simplify_url: string
  system: string
  tier: Tier
  tier_reason: string
  on_easy_list: boolean
  is_open: boolean
  in_us: boolean
  date_posted: number
  first_seen_at: string
  closed_at: string | null
  priority: number
  notes: string | null
  skipped: boolean
  opened_at: string | null
  application_id: number | null
  application_status: string | null
  is_new: boolean
}

export interface RolesResponse {
  roles: Role[]
  new_badge_days: number
  stale_warning_weeks: number
}

export interface AppEvent {
  id: number
  from_status: string | null
  to_status: string
  at: string
  note: string | null
}

export interface Application {
  id: number
  role_id: string | null
  company: string
  title: string
  url: string | null
  tier: string | null
  date_applied: string
  status: string
  status_date: string
  resume_version: string | null
  cover_letter: number | null
  referral: string | null
  oa_deadline: string | null
  next_step: string | null
  next_step_date: string | null
  contact: string | null
  notes: string | null
  system: string | null
  role_is_open: number | null
  history: AppEvent[]
  flags: string[]
  days_since_applied: number | null
  oa_days_left: number | null
  is_easy: boolean
}

export interface AppStats {
  total: number
  applied_this_week: number
  response_rate: number | null
  by_stage: Record<string, number>
  easy: number
  other: number
}

export interface ApplicationsResponse {
  applications: Application[]
  stats: AppStats
  stages: string[]
  side_lane: string[]
}

export interface Status {
  last_sync_at: string | null
  upstream_sha: string | null
  upstream_time: string | null
  readme_count: number | null
  computed_count: number | null
  counts: { easy: number; other: number }
  error: string | null
  warnings: string[]
  sync_running: boolean
  sync_step: string
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export async function api<T>(path: string, init?: RequestInit & { json?: unknown }): Promise<T> {
  const { json, ...rest } = init ?? {}
  const res = await fetch(path, {
    ...rest,
    headers: json !== undefined ? { 'Content-Type': 'application/json', ...rest.headers } : rest.headers,
    body: json !== undefined ? JSON.stringify(json) : rest.body,
  })
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`
    try {
      const body = await res.json()
      if (body?.detail) msg = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, msg)
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T)
}

export interface Company {
  name: string
  link_2018: string
  location_2018: string | null
  link_status: string
  working_link: string | null
  link_note: string | null
  checked_by: string | null
  checked_at: string | null
  verdict: string | null
  hiring_status: string | null
  summer2027_open: number | null
  summer2027_easy_apply: number | null
  open_any_term: number | null
  best_posting: string | null
  best_posting_url: string | null
  successor_note: string | null
  successor_summer2027_open: number | null
  successor_names: string[]
  ats_system: string | null
  ats_interns_open: number | null
  ats_intern_titles: string[]
  systems: string[]
  is_easy: boolean
  still_easy: string
  group: string
  watch: boolean
  notes: string | null
  blocked: boolean
  checked_by_hand: boolean
  problem: string | null
}

export interface CompaniesResponse {
  companies: Company[]
  groups: string[]
  last_verified_at: string | null
}
