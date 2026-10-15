# Internship Autopilot

A private Mac app that collects Summer 2027 internships from two GitHub lists, shows Easy apply
roles first, tracks applications, sends a daily digest, and prepares each application so you only
review and click Submit. It never submits anything itself. The full plan is `SPEC.md`; standing
rules are in `CLAUDE.md`.

Open it at **http://localhost:8765** (localhost only).

## Setup

```sh
brew install uv node
uv sync                                        # Python 3.12 backend
(cd frontend && npm install && npm run build)  # the app's UI
uv run intern sync                             # first run imports the Oct 15 seed, then syncs live
uv run intern verify-easy                      # check all 417 easy-application company links
uv run intern schedule install                 # keep the server running; schedule sync/verify/backup
```

The two source lists are separate git clones under `sources/` (gitignored), each with an
`upstream` remote (pushes to `upstream` are disabled):

- `sources/Summer2027-Internships`: fork of SimplifyJobs/Summer2027-Internships (`dev`)
- `sources/easy-application`: fork of j-delaney/easy-application (`master`)

### Drafted answers (optional)

Prep copies form fields from your profile without any API. To have it draft tailored answers,
put your Claude API key in `.env` (gitignored):

```sh
echo 'ANTHROPIC_API_KEY=sk-ant-...' > .env
```

Then fill in **Profile & answers** in the app (saved to `profile/`, gitignored). Drafts use only
your profile, your saved answers and the posting/company facts; anything missing appears as
`[NEEDS YOUR INPUT: ...]`. Eligibility answers (work authorization, sponsorship, GPA, graduation
date, age, U.S.-person status) are always copied, never drafted.

## Add it to the Dock (opens like a Mac app)

1. Open **http://localhost:8765** in Safari.
2. Choose **File → Add to Dock…** (Safari 17 or later), name it "Internship Autopilot", click **Add**.
3. It now opens in its own window from the Dock and Launchpad. The server runs in the
   background (`intern schedule install`), so it's always ready.

## Commands

| Command | What it does |
|---|---|
| `uv run intern serve` | Run the web app (the LaunchAgent does this for you) |
| `uv run intern sync [--no-fetch]` | Fast-forward the Simplify fork and update roles; notifies on new roles |
| `uv run intern verify-easy [--limit N] [--no-llm]` | Re-check easy-application company links (cached 24 h) |
| `uv run intern prep <role-id> [--note "..."]` | Fetch a role's questions and prepare answers |
| `uv run intern backup` | Back up the database to `data/backups/` (keeps 30) |
| `uv run intern schedule install\|uninstall\|status` | Manage the LaunchAgents |
| `uv run intern seed` | Import the seed files into an empty database |

Background jobs (`~/Library/LaunchAgents/com.internship-autopilot.*`): the server (always on),
sync at 08:00 and 18:00, verify-easy Sundays at 09:00, backup daily at 03:00. Times live in
`config.yaml`; logs go to `logs/`.

## Keyboard shortcuts (Roles tab)

`j`/`k` move · `o` apply · `a` mark applied · `p` prep · `s` skip · `/` search

## Tests

```sh
uv run pytest                                  # backend (fixtures; no network)
cd frontend && npm test                        # filter logic (Vitest)
cd frontend && npm run e2e                     # Playwright UI tests on a throwaway .e2e/ database
```

Playwright's Chromium is installed inside `node_modules`
(`PLAYWRIGHT_BROWSERS_PATH=0 npx playwright install chromium`).
