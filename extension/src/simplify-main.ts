// Runs in simplify.jobs's own JavaScript world (manifest "world": "MAIN"), from the start of the page, so it
// sees the job data Simplify's page downloads to draw my tracker. Read-only: it copies JSON responses the page
// already received and hands them to the extension (simplify.ts); it never makes requests or changes the page.
const SOURCE = 'autopilot-simplify'
const MAX = 8_000_000

// Only my tracker's list of jobs: not my resume, preferences or anything else the page loads.
const TRACKER_API = /\/candidate\/me\/tracker\/?\?/

function pass(url: string, body: string) {
  if (body.length > MAX || !TRACKER_API.test(url)) return
  window.postMessage({ source: SOURCE, url, body }, location.origin)
}

const origFetch = window.fetch
window.fetch = async function (...args: Parameters<typeof fetch>) {
  const res = await origFetch.apply(this, args)
  try {
    if ((res.headers.get('content-type') ?? '').includes('json')) {
      void res.clone().text().then((t) => pass(res.url, t)).catch(() => {})
    }
  } catch {
    /* never break the page */
  }
  return res
}

const origOpen = XMLHttpRequest.prototype.open
XMLHttpRequest.prototype.open = function (this: XMLHttpRequest, method: string, url: string | URL, ...rest: unknown[]) {
  this.addEventListener('load', () => {
    try {
      if ((this.getResponseHeader('content-type') ?? '').includes('json') && typeof this.responseText === 'string') {
        pass(String(url), this.responseText)
      }
    } catch {
      /* never break the page */
    }
  })
  return (origOpen as (...a: unknown[]) => void).call(this, method, url, ...rest)
} as typeof XMLHttpRequest.prototype.open

export {}
