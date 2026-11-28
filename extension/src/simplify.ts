// On simplify.jobs (where I'm already signed in), send what Simplify shows about my applications to the app,
// so jobs Simplify lists as applied are marked Applied there too: the job data Simplify's page downloads
// (copied by simplify-main.ts). Read-only: nothing is clicked, typed or changed.
let total = 0

function note(msg: string) {
  let el = document.getElementById('autopilot-simplify-note')
  if (!el) {
    el = document.createElement('div')
    el.id = 'autopilot-simplify-note'
    el.style.cssText =
      'position:fixed;bottom:16px;right:16px;z-index:2147483647;background:#111827;color:#fff;font:13px system-ui;padding:8px 12px;border-radius:8px;max-width:360px'
    document.documentElement.appendChild(el)
  }
  el.textContent = msg
}

async function send(payload: { json: string; source_url: string }) {
  try {
    const res = await chrome.runtime.sendMessage({ type: 'simplify', url: location.href, ...payload })
    if (res?.error) return note(`Autopilot: couldn't read Simplify (${res.error})`)
    total += res?.marked?.length ?? 0
    if (total) note(`Autopilot: marked ${total} job${total === 1 ? '' : 's'} Applied in the app from Simplify`)
  } catch {
    /* not paired */
  }
}

window.addEventListener('message', (e) => {
  if (e.source !== window || e.data?.source !== 'autopilot-simplify') return
  void send({ json: e.data.body, source_url: e.data.url })
})

export {}
