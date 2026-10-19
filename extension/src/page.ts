// Runs in the page's own JavaScript world (manifest "world": "MAIN") so it can reach React dropdowns
// (react-select), which ignore simulated clicks and key presses. It only reads options and selects the
// option the content script asks for, exactly as choosing it by hand would; it never touches buttons.
// Requests and replies travel as JSON strings on window events (objects don't cross worlds).

interface SelectOption {
  label?: string
  value?: unknown
}
interface SelectInstance {
  props: {
    options?: SelectOption[]
    isMulti?: boolean
    loadOptions?: (...args: unknown[]) => unknown
    onInputChange?: (value: string, meta: { action: string; prevInputValue: string }) => void
    handleScrolledToBottom?: unknown
    getOptionLabel?: (o: SelectOption) => string
    value?: SelectOption | SelectOption[] | null
  }
  selectOption: (o: SelectOption) => void
  clearValue?: () => void
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))

function selectOf(el: Element | null): SelectInstance | null {
  if (!el) return null
  const key = Object.keys(el).find((k) => k.startsWith('__reactFiber$'))
  if (!key) return null
  // biome-ignore lint: React internals
  for (let f = (el as any)[key]; f; f = f.return) {
    const s = f.stateNode
    if (s && typeof s.selectOption === 'function' && s.props) return s as SelectInstance
  }
  return null
}

const labelOf = (s: SelectInstance, o: SelectOption) => (s.props.getOptionLabel ? s.props.getOptionLabel(o) : String(o.label ?? ''))
const find = (id: string) => document.querySelector(`[data-autopilot-key="${CSS.escape(id)}"]`)

function flatten(options: SelectOption[] | undefined): SelectOption[] {
  // grouped options: [{label, options: [...]}]
  return (options ?? []).flatMap((o) => ((o as { options?: SelectOption[] }).options ? (o as { options: SelectOption[] }).options : [o]))
}

async function search(s: SelectInstance, el: Element, term: string): Promise<SelectOption[]> {
  const load = s.props.loadOptions
  if (load) {
    if (s.props.handleScrolledToBottom !== undefined) {
      // react-select-async-paginate: loadOptions(search, loadedOptions, additional) -> {options}
      const r = (await load(term, [], { page: 1 })) as { options?: SelectOption[] }
      return flatten(r?.options)
    }
    // react-select/async: loadOptions(input, callback) -> promise or callback
    return flatten(
      await new Promise<SelectOption[]>((resolve) => {
        const p = load(term, (opts: SelectOption[]) => resolve(opts)) as Promise<SelectOption[]> | undefined
        if (p && typeof p.then === 'function') p.then(resolve, () => resolve([]))
        setTimeout(() => resolve([]), 8000)
      }),
    )
  }
  // Options fetched by the page when the text changes (e.g. Greenhouse's city lookup).
  s.props.onInputChange?.(term, { action: 'input-change', prevInputValue: '' })
  for (let i = 0; i < 40; i++) {
    await sleep(200)
    const now = selectOf(el)
    const opts = flatten(now?.props.options)
    if (opts.length) return opts
  }
  return []
}

type Req =
  | { id: string; op: 'options'; key: string }
  | { id: string; op: 'select'; key: string; labels: string[] }
  | { id: string; op: 'search'; key: string; terms: string[] }
  | { id: string; op: 'choose'; key: string; label: string }
  | { id: string; op: 'current'; key: string }
  | { id: string; op: 'hydrated' }

const lastSearch = new Map<string, SelectOption[]>()

async function handle(req: Req): Promise<unknown> {
  if (req.op === 'hydrated') {
    // Ready when there are no React dropdowns, or every one has its React instance.
    const combos = [...document.querySelectorAll('input[role=combobox]')].filter((e) => !e.id.startsWith('iti'))
    return { ready: combos.every((e) => selectOf(e)) }
  }
  const el = find(req.key)
  const s = selectOf(el)
  if (!el || !s) return { found: false }
  switch (req.op) {
    case 'options': {
      const opts = flatten(s.props.options)
      const isAsync = !!s.props.loadOptions || opts.length === 0
      return { found: true, multi: !!s.props.isMulti, async: isAsync, options: opts.map((o) => labelOf(s, o)) }
    }
    case 'current': {
      const v = s.props.value
      const list = Array.isArray(v) ? v : v ? [v] : []
      return { found: true, values: list.map((o) => labelOf(s, o)) }
    }
    case 'select': {
      const opts = flatten(s.props.options)
      const chosen: string[] = []
      for (const label of req.labels) {
        const o = opts.find((x) => labelOf(s, x) === label)
        if (o) {
          s.selectOption(o)
          chosen.push(label)
          await sleep(30)
        }
      }
      return { found: true, chosen }
    }
    case 'search': {
      for (const term of req.terms) {
        const opts = await search(s, el, term)
        if (opts.length) {
          lastSearch.set(req.key, opts)
          return { found: true, term, options: opts.map((o) => labelOf(s, o)) }
        }
      }
      return { found: true, options: [] }
    }
    case 'choose': {
      const o = (lastSearch.get(req.key) ?? []).find((x) => labelOf(s, x) === req.label)
      if (!o) return { found: true, chosen: null }
      selectOf(el)?.selectOption(o)
      return { found: true, chosen: req.label }
    }
  }
}

window.addEventListener('autopilot:req', (e: Event) => {
  const detail = (e as CustomEvent<string>).detail
  if (typeof detail !== 'string') return
  let req: Req
  try {
    req = JSON.parse(detail)
  } catch {
    return
  }
  handle(req).then(
    (res) => window.dispatchEvent(new CustomEvent('autopilot:res', { detail: JSON.stringify({ id: req.id, res }) })),
    (err) => window.dispatchEvent(new CustomEvent('autopilot:res', { detail: JSON.stringify({ id: req.id, res: { found: false, error: String(err) } }) })),
  )
})

export {}
