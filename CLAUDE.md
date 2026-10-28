# Internship Autopilot

A private Mac app (FastAPI + SQLite backend, React frontend at http://localhost:8765) that
collects Summer 2027 internships from two GitHub lists, shows Easy apply roles before everything
else, tracks my applications, sends a daily digest, and prepares each application for me to
submit. The full plan is `SPEC.md`. Build it phase by phase (SPEC §12) and stop after each
phase's acceptance checks.

## Hard rules
- Never submit an application, create an employer account, enter passwords or solve CAPTCHAs.
  I submit every application myself. The extension (SPEC §15) only fills fields: it never
  clicks Submit, Next or any other button. The one exception: it may open a Workday dropdown
  (drawn as a button) to choose an option in it, never Save and Continue, Next, Back or Submit.
- Run on localhost only. Never commit personal data: `profile/`, `data/*.db`, `data/backups/`,
  `prep/`, `logs/` and `.env` stay gitignored.
- The two sources are my forks of SimplifyJobs/Summer2027-Internships and
  j-delaney/easy-application, cloned to `sources/Summer2027-Internships` and
  `sources/easy-application` inside this project (gitignored; SPEC §3). Only `git fetch` /
  `git merge --ff-only` there; never write to them.
- Never look at, use or change anything outside `~/internship-autopilot`. In particular,
  `~/summer-2027-internships` is someone else's project, not my fork; ignore it.
- Drafted answers use only facts from `profile/`, `answers.yaml` and the job description.
  Missing facts become `[NEEDS YOUR INPUT: ...]`. Never draft eligibility answers (work
  authorization, sponsorship, GPA, graduation date, age); copy them from the profile.
- Don't ask me to verify links or listings by hand; the verifier (SPEC §9.2) finds
  replacements itself. Only `BLOCKED` results go to me.
- Polite HTTP: 1 request at a time per host, 10 total, one retry, cache results.
- Fail loudly: schema changes, parse errors and count mismatches stop the sync and show an
  error banner; never drop roles silently.

## Commands (once built)
- `uv run intern serve` / `uv run intern sync` / `uv run intern verify-easy`
- `uv run intern schedule install|uninstall|status`
- `uv run pytest`, `npm test`, `npx playwright test`

## Reference
- `data/`: seed files from Oct 15, 2026 (open roles split into Easy apply and Everything else;
  verified easy-application companies)
- `reference/`: the scripts that produced the seed files; port their logic, don't import them
