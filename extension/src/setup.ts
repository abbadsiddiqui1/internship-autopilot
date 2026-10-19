// Pairing page: exchanges the app's one-time code for its token (stored in chrome.storage.local).
const form = document.getElementById('pair') as HTMLFormElement
const result = document.getElementById('result')!

async function refresh() {
  const s = await chrome.runtime.sendMessage({ type: 'status' })
  ;(document.getElementById('app') as HTMLInputElement).value = s.app
  result.textContent = s.paired ? `Paired with ${s.app} ✓` : s.error ?? 'Not paired yet.'
}

form.addEventListener('submit', async (e) => {
  e.preventDefault()
  const code = (document.getElementById('code') as HTMLInputElement).value
  const app = (document.getElementById('app') as HTMLInputElement).value.replace(/\/$/, '')
  const res = await chrome.runtime.sendMessage({ type: 'pair', code, app })
  result.textContent = res?.error ? res.error : 'Paired ✓ Open an application and click the extension icon for the side panel.'
  if (!res?.error) await refresh()
})

void refresh()

export {}
