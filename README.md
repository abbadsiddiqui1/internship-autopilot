# Internship Autopilot

A personal Mac app and Chrome extension that turn a ~1,400-role internship search into a short daily
routine: it syncs Summer 2027 postings from two public GitHub lists, ranks the ones with simple
applications first, prepares each application ahead of time, and fills the form in the browser so I
only review and press Submit. **It never submits anything itself.** A person stays in charge of every
application.

**Stack:** Python 3.12 · FastAPI · SQLite · React + TypeScript (Vite, Tailwind, TanStack Table) ·
Chrome extension (Manifest V3) · Claude API (optional) · Playwright · pytest · Vitest

## What it does

- **Sync with built-in checks.** Pulls the SimplifyJobs list twice a day, applies the list's own
  open-role rules (ported from its Python source, read at sync time), and checks the result against
  the count printed in the list's README. Any mismatch, schema change or parse error stops the sync with
  a banner instead of silently dropping roles. This once caught a one-hour daylight-saving difference
  in how upstream ages postings.
- **Ranks what's quick to apply to.** Classifies 1,400+ open roles by application system (20+ systems: Greenhouse,
  Lever, Ashby, Workday, iCIMS and more) and puts one-page, no-account forms first. Filters for
  category, location (US only), degree, sponsorship and recency.
- **Prepares applications in the background.** After each sync it fetches each new posting's form
  questions from the job board's public API and maps them to profile fields: contact, education,
  eligibility, EEO and links. With an API key, it drafts written answers from my own notes and the
  posting, marks any missing fact as `[NEEDS YOUR INPUT]` and flags drafts too similar to ones already
  sent. Eligibility answers (work authorization, sponsorship, GPA, dates) are always copied, never written by the model.
- **Fills forms in the browser.** A Chrome extension with adapters for Greenhouse, Lever, Ashby and
  Workday, plus a label-matching filler for 10 other systems. It handles React-controlled inputs,
  custom dropdowns, type-ahead location pickers and resume uploads. It never clicks Submit, Next or
  any navigation button, never touches passwords, verification codes or CAPTCHAs, and never overwrites
  anything typed by hand. Tests replay saved forms offline with a tripwire that fails on any button
  click or form submission.
- **Runs apply sessions.** "Start session" walks through the prepared roles. The extension detects
  each system's confirmation page, logs the application with the answers sent, and offers the next role.
- **Builds a resume for each role type.** Builds a one-page PDF for each role category (software, ML,
  product, quant) from the profile, word for word, with per-variant bullet and section choices.
  Printed by headless Chrome.
- **Tracks and nudges.** Application tracker with statuses and follow-ups, a Today view, a macOS
  daily digest, backups and LaunchAgent scheduling.

## Engineering notes

- **Local-only and locked down.** The API listens on localhost and needs a token: the web UI gets an
  HttpOnly SameSite=Strict cookie, and the extension pairs with a one-time code. Requests from any
  other origin are refused.
- **Polite HTTP.** One request at a time per host, 10 in total, one retry, responses cached. It
  doesn't get around bot protection: sites that block automation are reported, not worked around.
- **Personal data stays out of git.** The profile, resume, database, prep, logs and API key are
  gitignored, and tests use a fictional "Test Person". Saved copies of company application pages used
  by the extension's end-to-end tests are also kept out of the repo (see Tests).
- **About 9,000 lines of code:** 5.2k lines of Python, 2.8k lines of React/TypeScript and 1.5k lines
  for the extension. Tests cover each part: about 140 pytest tests, plus Vitest and Playwright suites
  for the UI and the extension.

The full plan is in `SPEC.md`; standing rules for the coding agent that helped build it are in `CLAUDE.md`.

## Running it yourself

Open it at **http://localhost:8765** (localhost only).

### Setup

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

## Autopilot Fill: the Chrome extension (SPEC §15)

Fills application forms from your profile and prep: Greenhouse and Lever (hosted or embedded on company
sites) and Ashby, each with its own adapter, plus a general label-matching filler on the other Easy apply
systems (JazzHR, Workable, Rippling, Jobvite, BambooHR, Pinpoint, SmartRecruiters, Recruitee, Teamtailor,
Breezy). On any other site, open the side panel and press **Fill this page**: Chrome asks you to allow
that one site first. It never clicks Submit, Next or any other button, never touches passwords, verification codes
or CAPTCHAs, and never overwrites anything you typed. When you submit and the confirmation page appears,
it logs the application with the answers you sent.

```sh
(cd extension && npm install && npm run build)
```

1. Chrome → `chrome://extensions` → turn on **Developer mode** → **Load unpacked** → pick `extension/dist`.
2. Pin it. Its setup page opens; in the app go to **Profile → Show pairing code** and enter the code.
3. Press **Apply** in the app. The form fills in as the page loads: green = copied from your profile,
   amber = check it (drafts, picks from the site's own lists), red = needs you. Click the extension
   icon for the side panel.

Ashby's Yes/No questions look like buttons; the extension sets the hidden checkbox behind them instead
of clicking. It asks for the `tabs` permission only to read the current tab's address for **Fill this
page**. `npm run coverage` measures how much of real, live forms it fills (read-only, nothing sent) and
writes `logs/reports/fill-coverage-<date>.md`.

Attaching a file is the same as picking it yourself, so Greenhouse and Lever upload the resume to their
own servers straight away (Lever also reads it to pre-fill fields; the extension then corrects them).

The local API now needs a token: the app's page gets it as a cookie, the extension by pairing. If an
old tab shows "Not authorized", reload it.

### Simplify tracker

If you also track applications in Simplify, open your tracker at simplify.jobs: the extension reads the
tracker's own job list (read-only, in your signed-in browser) and marks each job Simplify lists as Applied
in the app, matched by Simplify's job ID. Saved-only jobs are left alone.

### Company sites with their own Greenhouse form

Some companies (Nintendo, Roku, Waymo) draw a Greenhouse form on their own site, where the extension doesn't
run. Prep finds the company's Greenhouse board through Greenhouse's public API, and **Apply** opens
Greenhouse's own copy of the form instead, which the extension fills.

### Which resume each role gets

Upload one resume per kind of role in **Profile → Documents**: SWE, AI / ML, Product / TPM, Security &
Identity, Platform Engineering and Fintech / Banks (plus a default). Each role gets the best fit, in
this order:
1. **The job title:** security and identity work, product or program management, platform, infra,
   cloud and SRE, or AI, ML and data.
2. **The company:** banks, trading firms, payments and other fintech; then AI companies.
3. **The list's category.**
4. **Otherwise the SWE resume.**

If a type isn't uploaded, the next best one is used. The prep panel shows which resume a role gets
and why, and **Use instead** switches it for that one role. The extension uploads that choice, and
the side panel shows it.

### Resumes by role type

Profile → **Resumes by role type** builds a one-page resume for each kind of role (the six types above) from
your profile, word for word. For each one, pick the projects,
experience and bullets it shows and the order of its sections, press **Build preview** to see the PDF,
then **Use** to send it with that kind of role. Until you press Use, the resume you uploaded is sent.
After you edit your profile, resumes in use are rebuilt when you save. The look is set in
`src/internship_autopilot/templates/resume.html`. Printing needs Google Chrome.

### Workday

Each company's Workday site is its own account: sign in (or create the account) yourself; the extension
fills nothing on sign-in pages. After that, each page fills as it opens, including Workday's dropdowns:
the extension opens each empty one and chooses the matching option. When none matches, the side panel
lists it ("Country: choose United States") for you to pick. You always press Save and Continue. The Profile tab lists the Workday sites you've signed in to (names only). On a Workday page that
isn't filled well, press **Save this form** in the side panel: it saves the page without any values to
`logs/captures/` so fill rules can be built for it.

## Apply sessions and background prep (SPEC §15.6)

After each sync, new roles that pass your saved Roles filters are prepared in the background, Easy apply
first, up to `prep.auto.max_per_day` (50) a day in `config.yaml`; the notification and Today say how many
are ready. **Today → Start session** (or **Start session** on the Roles tab for the roles shown) opens the
first role; the extension fills it; you review and submit; it logs the application from the confirmation
page and the side panel's **Next role** opens the next one. **Skip** moves on without applying, and later sessions leave that role out. If the confirmation page isn't recognized, **I submitted it · next** logs the role as Applied. The
banner under the header shows where you are on every tab.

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
cd extension && npm test && npm run e2e        # extension: unit tests, then real saved forms replayed offline
```

The extension's end-to-end tests replay saved copies of real application pages. Those copies include
the companies' own scripts, so they stay out of the repo; recreate them with
`cd extension && npm run capture` (read-only: it never fills or submits anything). Without them, those
tests are skipped.

Playwright's Chromium is installed inside `node_modules`
(`PLAYWRIGHT_BROWSERS_PATH=0 npx playwright install chromium`).
