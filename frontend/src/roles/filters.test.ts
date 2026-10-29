import type { Role } from '../api'
import { DEFAULT_FILTERS, ago, matches } from './filters'

const NOW = 1_800_000_000
const role = (over: Partial<Role> = {}): Role => ({
  id: 'r1', company: 'Acme', title: 'Software Engineer Intern', category: 'Software Engineering',
  locations: ['New York, NY'], terms: ['Summer 2027'], degrees: ["Bachelor's"], sponsorship: 'Other',
  url: 'https://jobs.lever.co/acme/1', simplify_url: '', system: 'Lever', tier: 'Easy apply', tier_reason: '',
  on_easy_list: false, is_open: true, in_us: true, date_posted: NOW - 5 * 86400, first_seen_at: '', closed_at: null,
  priority: 0, notes: null, skipped: false, opened_at: null, application_id: null, application_status: null,
  is_new: false, ...over,
})

test('degree filter keeps Bachelor\'s and no-degree roles', () => {
  expect(matches(role(), DEFAULT_FILTERS, NOW)).toBe(true)
  expect(matches(role({ degrees: [] }), DEFAULT_FILTERS, NOW)).toBe(true)
  expect(matches(role({ degrees: ['PhD'] }), DEFAULT_FILTERS, NOW)).toBe(false)
  expect(matches(role({ degrees: ['PhD'] }), { ...DEFAULT_FILTERS, degree: 'any' }, NOW)).toBe(true)
})

test('search matches every word across company, title and locations', () => {
  const f = { ...DEFAULT_FILTERS, q: 'acme york' }
  expect(matches(role(), f, NOW)).toBe(true)
  expect(matches(role(), { ...f, q: 'acme boston' }, NOW)).toBe(false)
})

test('location text or Remote', () => {
  expect(matches(role(), { ...DEFAULT_FILTERS, remote: true }, NOW)).toBe(false)
  expect(matches(role({ locations: ['Remote in USA'] }), { ...DEFAULT_FILTERS, remote: true }, NOW)).toBe(true)
  expect(matches(role(), { ...DEFAULT_FILTERS, location: 'new york', remote: true }, NOW)).toBe(true)
})

test('US only is on by default and hides roles outside the US', () => {
  const toronto = role({ locations: ['Toronto, ON, Canada'], in_us: false })
  expect(matches(toronto, DEFAULT_FILTERS, NOW)).toBe(false)
  expect(matches(toronto, { ...DEFAULT_FILTERS, usOnly: false }, NOW)).toBe(true)
})

test('views: skipped hidden by default, Skipped and Closed views', () => {
  expect(matches(role({ skipped: true }), DEFAULT_FILTERS, NOW)).toBe(false)
  expect(matches(role({ skipped: true }), { ...DEFAULT_FILTERS, view: 'skipped' }, NOW)).toBe(true)
  expect(matches(role({ is_open: false }), DEFAULT_FILTERS, NOW)).toBe(false)
  expect(matches(role({ is_open: false }), { ...DEFAULT_FILTERS, view: 'closed' }, NOW)).toBe(true)
})

test('posted within, sponsorship, hide applied, only new', () => {
  expect(matches(role(), { ...DEFAULT_FILTERS, postedWithin: 3 }, NOW)).toBe(false)
  expect(matches(role(), { ...DEFAULT_FILTERS, postedWithin: 7 }, NOW)).toBe(true)
  expect(matches(role(), { ...DEFAULT_FILTERS, sponsorship: 'not-specified' }, NOW)).toBe(true)
  expect(matches(role(), { ...DEFAULT_FILTERS, sponsorship: 'Offers Sponsorship' }, NOW)).toBe(false)
  expect(matches(role({ application_id: 3 }), { ...DEFAULT_FILTERS, hideApplied: true }, NOW)).toBe(false)
  expect(matches(role(), { ...DEFAULT_FILTERS, onlyNew: true }, NOW)).toBe(false)
})

test('ago', () => {
  expect(ago(NOW - 100, NOW)).toBe('today')
  expect(ago(NOW - 3 * 86400, NOW)).toBe('3d ago')
  expect(ago(NOW - 70 * 86400, NOW)).toBe('2mo ago')
})
