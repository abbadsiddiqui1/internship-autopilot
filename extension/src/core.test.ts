import { describe, expect, it } from 'vitest'
import { cleanLabel, looksSubmitted, NEVER, pickOption, sameOption, saysAlreadyApplied, summary } from './core'

describe('pickOption', () => {
  it('prefers the exact option', () => {
    expect(pickOption(['Computer Science and Engineering', 'Computer Science'], 'Computer Science')).toBe('Computer Science')
  })
  it('matches words as prefixes', () => {
    expect(pickOption(["Bachelor's Degree", "Master's Degree"], 'Bachelor')).toBe("Bachelor's Degree")
    expect(pickOption(['Lakemont University - SUNY'], 'Lakemont University')).toBe('Lakemont University - SUNY')
  })
  it('ignores small words like "of" and "at"', () => {
    const schools = ['Austin College', 'Stephen F. Austin State University', 'University of Texas - Austin']
    expect(pickOption(schools, 'University of Texas at Austin')).toBe('University of Texas - Austin')
  })
  it('narrows place names by state and leading text', () => {
    const places = [
      'Maple Hollow, New York, United States',
      'Maple Hollows Center, Utah, United States',
      'Township of Maple Hollow, New York, United States',
      'Maple Hollow, North Carolina, United States',
    ]
    expect(pickOption(places, 'Maple Hollow, New York')).toBe('Maple Hollow, New York, United States')
  })
  it('refuses to guess between equal matches', () => {
    expect(pickOption(['Austin, Texas, United States', 'Austin, Minnesota, United States'], 'Austin')).toBeNull()
    expect(pickOption(['Anything'], '')).toBeNull()
  })
})

describe('labels and options', () => {
  it('cleans required markers and whitespace', () => {
    expect(cleanLabel('  Country\n*')).toBe('Country')
    expect(cleanLabel('Full name ✱')).toBe('Full name')
  })
  it('finds the same option', () => {
    expect(sameOption(['Yes', 'No'], 'no')).toBe('No')
    expect(sameOption(['Yes', 'No'], 'Maybe')).toBeNull()
  })
  it('never touches passwords, captchas or codes', () => {
    for (const s of ['g-recaptcha-response', 'password', 'otp', 'verification_code', 'h-captcha-response', 'beecatcher']) expect(NEVER.test(s)).toBe(true)
    for (const s of ['first_name', 'question_123', 'email']) expect(NEVER.test(s)).toBe(false)
  })
})

describe('already applied', () => {
  it('recognizes the site saying I applied before', () => {
    expect(saysAlreadyApplied("You've already applied to this job.")).toBe(true)
    expect(saysAlreadyApplied('You have already submitted an application for this position')).toBe(true)
    expect(saysAlreadyApplied('Have you applied to Acme before? Yes / No')).toBe(false)
    expect(saysAlreadyApplied('Apply for this job')).toBe(false)
  })
})

describe('summary and confirmation pages', () => {
  it('summarizes field statuses', () => {
    expect(summary([{ status: 'fill' }, { status: 'review' }, { status: 'needs_input' }, { status: 'skip' }])).toBe(
      '2 filled · 1 to review · 1 need you',
    )
  })
  it('recognizes confirmation pages', () => {
    expect(looksSubmitted('https://job-boards.greenhouse.io/acme/jobs/1/confirmation', '', true)).toBe(true)
    expect(looksSubmitted('https://jobs.lever.co/acme/x/thanks', '', false)).toBe(true)
    expect(looksSubmitted('https://job-boards.greenhouse.io/acme/jobs/1', 'Thank you for applying!', false)).toBe(true)
    expect(looksSubmitted('https://job-boards.greenhouse.io/acme/jobs/1', 'Thank you for applying!', true)).toBe(false)
    expect(looksSubmitted('https://jobs.ashbyhq.com/acme/1/application', 'Your application was successfully submitted.', false)).toBe(true)
    expect(looksSubmitted('https://jobs.lever.co/acme/x/apply', 'Apply for this job', false)).toBe(false)
    expect(looksSubmitted('https://jobs.ashbyhq.com/acme/1/application', 'Thanks for applying! We will be in touch.', false)).toBe(true)
    expect(looksSubmitted('https://jobs.ashbyhq.com/acme/1/application', 'Thanks for applying!', true)).toBe(false)
  })
})
