// Fill coverage report (SPEC §12 Phase 9): how much of each Easy apply system's real forms the extension
// fills. Opens a few live postings per system with the fictional test person (.e2e-ext), read-only: every
// upload/POST to the outside is blocked, no button is ever clicked, nothing is submitted.
//
//   node scripts/fill-coverage.mjs [per-system=4]
// Writes logs/reports/fill-coverage-<date>.md and .csv.
import { execFileSync, spawn } from 'node:child_process'
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = dirname(fileURLToPath(import.meta.url))
const ROOT = resolve(HERE, '../..')
process.env.PLAYWRIGHT_BROWSERS_PATH ??= resolve(ROOT, 'frontend/node_modules/playwright-core/.local-browsers')
const { chromium } = await import('@playwright/test')

const URLS = process.argv.slice(2).filter((a) => a.startsWith('http')) // probe mode: just these, with field details
const PER = URLS.length ? 0 : Number(process.argv[2] ?? 4)
const APP = 'http://127.0.0.1:8767'
const EXT_ID = 'fdbfibhfiaaonjlakcekcnkogjmlkmhk'
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

// Sample postings: the newest open Easy apply roles per system (read-only query of the real database).
// Workable isn't sampled: its bot check (Cloudflare) blocks automated browsers after a few visits, so it
// can't be measured this way (one unblocked visit found and filled its 13 standard fields).
const SYSTEMS = ['Greenhouse', 'Lever', 'Ashby', 'SmartRecruiters', 'JazzHR', 'Rippling', 'Jobvite', 'BambooHR', 'Pinpoint']
const rows = URLS.map((url) => ({ system: 'Probe', company: new URL(url).host, url }))
for (const system of URLS.length ? [] : SYSTEMS) {
  // A plain read (sqlite3 -readonly can't open a database the app holds open in WAL mode).
  const out = execFileSync('sqlite3', ['-separator', '\t', resolve(ROOT, 'data/autopilot.db'),
    `SELECT system, company, url FROM roles WHERE is_open = 1 AND system = '${system}' ORDER BY date_posted DESC LIMIT ${PER}`], { encoding: 'utf8' })
  for (const line of out.trim().split('\n').filter(Boolean)) {
    const [s, company, url] = line.split('\t')
    rows.push({ system: s, company, url })
  }
}

// The test app with the fictional person.
execFileSync('uv', ['run', 'python', 'scripts/ext_e2e_env.py'], { cwd: ROOT, stdio: 'ignore' })
try {
  await fetch(`${APP}/`)
  throw new Error(`${APP} is already in use (a leftover test server?); stop it first`)
} catch (e) {
  if (String(e).includes('already in use')) throw e
}
// Its own process group, so stopping it also stops the uvicorn process uv starts.
const server = spawn('uv', ['run', 'intern', 'serve'], { cwd: ROOT, env: { ...process.env, INTERN_CONFIG: '.e2e-ext/config.yaml' }, stdio: 'ignore', detached: true })
const stopServer = () => { try { process.kill(-server.pid, 'SIGTERM') } catch {} }
process.on('exit', stopServer)
for (let i = 0; i < 60; i++) {
  try {
    if ((await fetch(`${APP}/`)).ok) break
  } catch {}
  await sleep(500)
}
const token = JSON.parse(readFileSync(resolve(ROOT, '.e2e-ext/auth.json'), 'utf8')).token

const dist = resolve(HERE, '../dist')
const ctx = await chromium.launchPersistentContext('', { channel: 'chromium', args: [`--disable-extensions-except=${dist}`, `--load-extension=${dist}`] })
// Only reads go out: GETs, and GraphQL queries (Ashby loads its form that way). Mutations, uploads and
// every other POST/PUT are blocked, so nothing about anyone can be sent or submitted.
await ctx.route(/^https:\/\//, (route) => {
  const r = route.request()
  if (r.method() === 'GET') return route.continue()
  let body = null
  try { body = r.postDataJSON() } catch {}
  const queries = (Array.isArray(body) ? body : [body]).filter(Boolean)
  const readOnly = queries.length && queries.every((q) => typeof q.query === 'string' && /^\s*query\b/.test(q.query))
  return readOnly ? route.continue() : route.abort()
})
const worker = ctx.serviceWorkers()[0] ?? (await ctx.waitForEvent('serviceworker'))
const setup = await ctx.newPage()
const code = (await (await setup.request.get(`${APP}/api/ext/pairing-code`, { headers: { 'x-autopilot-token': token } })).json()).code
await setup.goto(`chrome-extension://${EXT_ID}/setup.html`)
await setup.locator('details summary').click()
await setup.fill('#app', APP)
await setup.fill('#code', code)
await setup.click('button[type=submit]')
await setup.waitForSelector('text=Paired')
await setup.close()

const results = []
for (const row of rows) {
  const page = await ctx.newPage()
  let blocked = false
  if (URLS.length) page.on('console', (m) => { if (/autopilot/i.test(m.text())) console.log('   console:', m.text().slice(0, 300)) })
  page.on('response', (r) => { if (r.status() === 403 && r.request().resourceType() !== 'image') blocked = true })
  const res = { ...row, outcome: '', filled: 0, review: 0, need: 0, requiredNeed: 0, note: '' }
  try {
    await page.goto(row.url, { waitUntil: 'domcontentloaded', timeout: 45_000 })
    const pill = page.locator('#autopilot-pill')
    let done = false
    let opened = false
    for (let i = 0; i < 40 && !done; i++) {
      if (i === 12 && !opened) {
        // No form after 12 s: some sites show it only after their Apply button. This test harness (never
        // the extension) presses it, the way I would; outgoing POSTs are blocked so nothing can be sent.
        const reveal = page.locator('a:visible, button:visible').filter({ hasText: /^\s*(apply( now| for this job)?|i'?m interested)\s*$/i }).first()
        if (await reveal.count().catch(() => 0)) {
          await reveal.click({ timeout: 5000 }).catch(() => {})
          opened = true
          res.note = 'opened with the site’s Apply button'
        }
      }
      await sleep(1000)
      const frames = page.frames()
      for (const f of frames) if (await f.locator('#autopilot-pill').count().catch(() => 0)) done = /filled|need/.test((await f.locator('#autopilot-pill').textContent().catch(() => '')) ?? '')
      void pill
    }
    await sleep(3000)
    const tabId = await worker.evaluate(async (u) => (await chrome.tabs.query({})).find((t) => t.url === u || t.url?.startsWith(u.slice(0, 40)))?.id, page.url())
    const st = tabId == null ? null : await worker.evaluate(async (id) => (await chrome.storage.session.get(`tab:${id}`))[`tab:${id}`], tabId)
    if (st?.plan?.length) {
      const by = (s) => st.plan.filter((p) => p.status === s)
      res.filled = by('fill').length
      res.review = by('review').length
      res.need = by('needs_input').length
      res.requiredNeed = by('needs_input').filter((p) => p.required).length
      res.outcome = res.filled + res.review === 0 ? 'nothing filled' : res.requiredNeed === 0 ? 'complete' : 'partly'
      res.note = [opened ? '(opened with the site’s Apply button)' : '', ...by('needs_input').filter((p) => p.required).map((p) => p.label.slice(0, 50))].filter(Boolean).join('; ')
      if (URLS.length) for (const p of st.plan) console.log(`   ${p.status.padEnd(11)} ${p.type.padEnd(8)} ${String(p.key).slice(0, 24).padEnd(24)} ${p.label.slice(0, 50)} = ${String(p.value ?? '').slice(0, 40)}`)
    } else {
      if (URLS.length) console.log('   frames:', page.frames().map((f) => f.url().slice(0, 90)).join(' | '), '\n   dom:', await page.evaluate(() => ({ entries: document.querySelectorAll('[data-field-path]').length, forms: document.querySelectorAll('form').length, inputs: document.querySelectorAll('input').length, ap: !!(window).__ap })).then(JSON.stringify).catch(String))
      const hasApplyButton = await page.locator('button, a').filter({ hasText: /apply|interested/i }).count().catch(() => 0)
      const text = (await page.locator('body').innerText().catch(() => '')).slice(0, 4000)
      res.outcome = 'no form'
      res.note = blocked ? 'site blocked the automated browser (403)'
        : /no longer|not found|closed|expired|404/i.test(text) ? 'posting closed'
        : hasApplyButton ? 'form opens after you click the site’s Apply button'
        : 'no application form recognized'
    }
  } catch (e) {
    res.outcome = 'error'
    res.note = String(e).split('\n')[0].slice(0, 100)
  }
  results.push(res)
  console.log(`${res.system.padEnd(15)} ${res.outcome.padEnd(9)} filled ${res.filled}+${res.review}  need ${res.need} (${res.requiredNeed} required)  ${res.company}  ${res.note}`)
  await page.close()
}
await ctx.close()
stopServer()

// Report.
const date = new Date().toISOString().slice(0, 10)
const dir = resolve(ROOT, 'logs/reports')
mkdirSync(dir, { recursive: true })
const csv = ['system,company,url,outcome,filled,review,needs_input,required_needs_input,note',
  ...results.map((r) => [r.system, r.company, r.url, r.outcome, r.filled, r.review, r.need, r.requiredNeed, r.note].map((v) => `"${String(v).replace(/"/g, '""')}"`).join(','))]
writeFileSync(`${dir}/fill-coverage-${date}.csv`, csv.join('\n') + '\n')
const lines = [`# Fill coverage, ${date}`, '', `Sample: the ${PER} newest open roles per Easy apply system, fictional test profile, read-only (uploads and POSTs blocked, nothing submitted).`,
  'Workable is not sampled: its bot check blocks automated browsers. In Chrome the general filler runs there like on JazzHR.', '',
  '| System | Sampled | Filled with nothing required left | Filled, some required left for you | No form recognized | Avg fields filled |', '|---|---|---|---|---|---|']
for (const s of SYSTEMS) {
  const r = results.filter((x) => x.system === s)
  if (!r.length) continue
  const n = (o) => r.filter((x) => x.outcome === o).length
  const withForm = r.filter((x) => x.filled + x.review > 0)
  const avg = withForm.length ? (withForm.reduce((a, x) => a + x.filled + x.review, 0) / withForm.length).toFixed(1) : '–'
  lines.push(`| ${s} | ${r.length} | ${n('complete')} | ${n('partly')} | ${n('no form') + n('error') + n('nothing filled')} | ${avg} |`)
}
lines.push('', '## Each posting', '', '| System | Company | Outcome | Filled | Needs you (required) | Note |', '|---|---|---|---|---|---|')
for (const r of results) lines.push(`| ${r.system} | ${r.company} | ${r.outcome} | ${r.filled + r.review} | ${r.need} (${r.requiredNeed}) | ${r.note.replace(/\|/g, '/')} |`)
writeFileSync(`${dir}/fill-coverage-${date}.md`, lines.join('\n') + '\n')
console.log(`\nwrote logs/reports/fill-coverage-${date}.md and .csv`)
