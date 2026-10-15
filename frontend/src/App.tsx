const TABS = ['Roles', 'My applications', 'Companies', 'Today', 'Profile & answers'] as const

export default function App() {
  return (
    <div className="min-h-screen bg-white text-zinc-900 dark:bg-zinc-950 dark:text-zinc-100">
      <header className="flex items-center gap-6 border-b border-zinc-200 px-6 py-3 dark:border-zinc-800">
        <h1 className="text-lg font-semibold">Internship Autopilot</h1>
        <nav aria-label="Tabs" className="flex gap-1">
          {TABS.map((tab, i) => (
            <button
              key={tab}
              type="button"
              aria-current={i === 0 ? 'page' : undefined}
              className="rounded px-3 py-1.5 text-sm text-zinc-600 hover:bg-zinc-100 aria-[current=page]:bg-zinc-900 aria-[current=page]:text-white dark:text-zinc-400 dark:hover:bg-zinc-800 dark:aria-[current=page]:bg-zinc-100 dark:aria-[current=page]:text-zinc-900"
            >
              {tab}
            </button>
          ))}
        </nav>
      </header>
      <main className="px-6 py-8">
        <section aria-labelledby="easy-heading">
          <h2 id="easy-heading" className="text-base font-semibold">Easy apply</h2>
          <p className="mt-1 text-sm text-zinc-500">Roles arrive in Phase 1 (sync) and Phase 2 (Roles tab).</p>
        </section>
        <section aria-labelledby="else-heading" className="mt-8">
          <h2 id="else-heading" className="text-base font-semibold">Everything else</h2>
        </section>
      </main>
    </div>
  )
}
