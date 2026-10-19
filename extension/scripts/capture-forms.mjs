// One-time capture of real application forms (SPEC §15.7). Read-only: it loads each page, waits for
// the form to render and records the traffic to a HAR the extension tests replay offline. It never
// types into, clicks or submits anything, and the fresh browser profile holds no personal data.
//
//   node scripts/capture-forms.mjs greenhouse https://job-boards.greenhouse.io/acme/jobs/123 [key=term ...]
//
// key=term pairs also record a type-to-search dropdown's lookup (Greenhouse school, degree, city) for the
// fictional test person's values, so the tests can replay it. That's a read-only GET the page makes
// itself when someone types; nothing is selected or entered.
import { mkdirSync, writeFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

process.env.PLAYWRIGHT_BROWSERS_PATH ??= resolve(dirname(fileURLToPath(import.meta.url)), '../../frontend/node_modules/playwright-core/.local-browsers')
const { chromium } = await import('@playwright/test')

const FORM = {
  greenhouse: 'form, #application_form, #application-form',
  lever: 'form#application-form, .application-form, form',
  ashby: 'form, [class*="application-form"], input[type=file]',
  smartrecruiters: 'form, oc-oneclick-form, input',
  workable: 'form input[name=email], form input[type=email]',
  jazzhr: 'form input[type=email], form input[name*=email]',
}

const [name, url, ...searches] = process.argv.slice(2)
if (!name || !url) {
  console.error('usage: capture-forms.mjs <fixture-name> <url>')
  process.exit(2)
}
const system = name.replace(/[-_].*$/, '')
const out = resolve(dirname(fileURLToPath(import.meta.url)), '../../tests/fixtures/forms')
mkdirSync(out, { recursive: true })

const browser = await chromium.launch()
const context = await browser.newContext({
  recordHar: { path: `${out}/${name}.har.zip`, mode: 'full' },
  userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36 internship-autopilot/1.0 (personal job search)',
})
const page = await context.newPage()
await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 45_000 })
await page.waitForSelector(FORM[system] ?? 'form', { timeout: 30_000 })
await page.waitForLoadState('networkidle', { timeout: 20_000 }).catch(() => {})
await page.waitForTimeout(1500)
for (const pair of searches) {
  const [key, term] = pair.split(/=(.*)/s)
  const n = await page.evaluate(async ([key, term]) => {
    const el = document.getElementById(key) ?? document.querySelector(`[data-field-path="${key}"] input[role=combobox]`)
    if (!el) return -1
    const fk = Object.keys(el).find((k) => k.startsWith('__reactFiber$'))
    let s = null
    for (let f = fk ? el[fk] : null; f; f = f.return) if (f.stateNode?.selectOption) { s = f.stateNode; break }
    if (!s) {
      // A type-ahead that isn't react-select (Ashby): type the term the way the extension does.
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, term)
      el.dispatchEvent(new Event('input', { bubbles: true }))
      el.dispatchEvent(new Event('change', { bubbles: true }))
      el.dispatchEvent(new FocusEvent('focus'))
      await new Promise((r) => setTimeout(r, 3000))
      return document.querySelectorAll('[role=option]').length
    }
    if (s.props.loadOptions && s.props.handleScrolledToBottom !== undefined) return ((await s.props.loadOptions(term, [], { page: 1 }))?.options ?? []).length
    s.props.onInputChange?.(term, { action: 'input-change', prevInputValue: '' })
    await new Promise((r) => setTimeout(r, 3000))
    return -2
  }, [key, term])
  console.log(`  search ${key}=${term}: ${n}`)
}
await page.waitForLoadState('networkidle', { timeout: 10_000 }).catch(() => {})
writeFileSync(`${out}/${name}.url`, page.url() + '\n')
writeFileSync(`${out}/${name}.rendered.html`, await page.content())
await context.close() // writes the HAR
await browser.close()
console.log(`saved ${out}/${name}.har.zip (${page.url()})`)
