import { DEFAULT_FILTERS, type Filters } from './filters'

const KEY = 'roles.filters.v1'

export function loadFilters(): Filters {
  try {
    const raw = localStorage.getItem(KEY)
    return raw ? { ...DEFAULT_FILTERS, ...JSON.parse(raw) } : { ...DEFAULT_FILTERS }
  } catch {
    return { ...DEFAULT_FILTERS }
  }
}

export function saveFilters(f: Filters): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(f))
  } catch {
    /* storage unavailable: filters just won't be remembered */
  }
}

/** Jump to the Roles tab searching for a company (used by the Companies tab). */
export function openRolesFor(q: string): void {
  saveFilters({ ...loadFilters(), q, view: 'open', categories: [], location: '', remote: false, onlyNew: false })
  window.location.hash = 'roles'
}
