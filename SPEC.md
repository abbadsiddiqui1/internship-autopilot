# Internship Autopilot: Master Spec

Everything for this project in one place, written for Claude Code to build. It replaces every
earlier version (including the Excel tracker, which is dropped).

**What it is:** a private app on my Mac that collects Summer 2027 internships from two GitHub
lists, puts the easiest applications first, tracks every application I submit, tells me about
new roles every day, and prepares each application so I only have to review and click Submit.

**How to build it:** phase by phase (§12). After each phase, run its acceptance checks, show me
the results, and stop until I say continue.

---

## 1. My requirements

1. **Interactive tracker, not Excel.** I'm on a Mac and don't have Excel. The tracker is a local
   web app I open in my browser (and can add to the Dock so it feels like an app).
2. **Two sections, easy first.** Every open role is either **Easy apply** (one page, no account,
   resume upload fills most fields) or **Everything else**. Easy apply always shows first.
   This applies to all roles, not just companies from the old easy-application list.
3. **Two sources, both my forks:**
   - `SimplifyJobs/Summer2027-Internships`: the main list, updated several times a day.
   - `j-delaney/easy-application`: an old list (last updated April 2018). Every company's link
     is verified, and dead links are replaced with the company's current careers page (or
     its new owner's, if it was acquired).
4. **A second tracker for applications I've submitted**, with status from Applied through Offer.
5. **Automate everything except Submit:** finding roles, daily alerts, pulling each form's
   questions, drafting answers from my own information, opening the application and filling
   it in with the project's own Chrome extension (§15), and keeping statuses current.
6. **I don't verify anything by hand.** The app checks links and listings itself and only asks
   me when it truly can't decide.

---

## 2. Ground rules (every phase)

1. **I submit every application myself.** The app and its extension never click Submit (or
   Next/Continue on multi-page forms), create employer accounts, enter passwords, solve
   CAPTCHAs or enter email verification codes. They open the page, fill in fields, and hand
   me the prep; I review and submit.
2. **Private by default.** Runs on `localhost` only. My profile, answers, applications and
   database never go into the forks (forks of public repos are public) and are gitignored in
   this project's own private repo. The only data that leaves the Mac is what's sent to the
   Claude API when I ask for drafted answers.
3. **Never invent facts about me.** Drafts use only my profile, my saved answers and the job
   description. Missing facts become `[NEEDS YOUR INPUT: ...]`. Eligibility answers (work
   authorization, sponsorship, GPA, graduation date, age) are copied from my profile, never
   drafted.
4. **Polite network use.** One request at a time per host, 10 total, honest User-Agent
   (`internship-autopilot/1.0 (personal job search)`), one retry with backoff, cached results.
   No scraping LinkedIn, Handshake or Glassdoor.
5. **Fail loudly.** A schema change, parse error or count mismatch stops the sync and shows a
   clear error banner in the app; it never silently drops roles.

---

## 3. Tech stack

| Part | Choice |
|---|---|
| Machine | macOS, Apple silicon |
| Backend | Python 3.12, `uv`, FastAPI + Uvicorn, SQLite (`data/autopilot.db`), `httpx` (async), `selectolax` (HTML), `pyyaml`, `anthropic` SDK, `typer` for the CLI |
| Frontend | React + TypeScript + Vite, Tailwind CSS, TanStack Table (sorting/filtering/virtual rows), dnd-kit (drag-and-drop board) |
| Serving | FastAPI serves the built frontend; app at `http://localhost:8765` |
| Background jobs | `launchd` LaunchAgents (server always running; scheduled sync and checks) |
| Notifications | macOS notifications via `osascript` |
| Browser for applying | Google Chrome with the project's own **Autopilot Fill** extension (§15; replaces Simplify Copilot, whose AI features are paid); the app opens Apply links with `open -a "Google Chrome" <url>` (configurable; falls back to the default browser) |
| Tests | `pytest` + `respx` (backend), Vitest + Testing Library (frontend), Playwright smoke test of the UI |

Project folder: `~/internship-autopilot` (a new, separate private repo). Both source lists are
cloned **inside it**, under `sources/` (gitignored; each is its own git repo):

| Path | Clone of | `upstream` remote |
|---|---|---|
| `sources/Summer2027-Internships` | my fork of **SimplifyJobs/Summer2027-Internships** | `https://github.com/SimplifyJobs/Summer2027-Internships.git` (branch `dev`) |
| `sources/easy-application` | my fork of **j-delaney/easy-application** | `https://github.com/j-delaney/easy-application.git` (branch `master`) |

Finding my forks: if `gh` is logged in, get my username with `gh api user --jq .login`;
otherwise ask me for my GitHub username, once. My forks are then
`https://github.com/<me>/Summer2027-Internships` and `https://github.com/<me>/easy-application`;
confirm each fork's parent is the repo in the table (`gh repo view <me>/<name> --json parent`).
If I haven't forked one yet, clone the original repo URL instead (the app only reads these).

**Never use, read or change any folder outside `~/internship-autopilot`.** In particular,
`~/summer-2027-internships` on my Mac is someone else's project, not my fork; ignore it.

All paths come from `config.yaml`:

```yaml
simplify_repo: sources/Summer2027-Internships
easy_repo: sources/easy-application
```

---

## 4. Source data (facts verified Oct 15, 2026)

### 4.1 SimplifyJobs/Summer2027-Internships (main source)

- Default branch `dev`. Data file: `.github/scripts/listings.json` (~13 MB, ~17,300 objects
  across all terms). Read this file, not the README tables.
- Keep the fork current: remote `upstream = https://github.com/SimplifyJobs/Summer2027-Internships.git`,
  then `git fetch upstream dev && git merge --ff-only upstream/dev`. If fast-forward fails,
  stop and report; never force.
- Every listing has these 15 keys: `id` (UUID, stable, unique), `company_name`, `title`,
  `url` (application link), `company_url` (Simplify company page), `locations` (list),
  `terms` (list, e.g. `"Summer 2027"`), `category`, `degrees` (list, may be empty),
  `sponsorship` (`"Other"` on 99%+ of rows = unknown; also `"Does Not Offer Sponsorship"`,
  `"U.S. Citizenship is Required"`, `"Offers Sponsorship"`), `active`, `is_visible`,
  `date_posted` and `date_updated` (Unix seconds), `source`.
- Category names: map `Software`→`Software Engineering`, `Product`→`Product Management`,
  `AI/ML/Data`→`Data Science, AI & Machine Learning`, `Quant`→`Quantitative Finance`,
  `Hardware`→`Hardware Engineering`; long names pass through.
- **"Open Summer 2027 role"** (identical to the repo's own README logic in
  `list_updater/commands.py` and `listings.py`): `is_visible`; some term contains
  `"Summer 2027"`; `date_posted > 1777618800` (May 1, 2026 PT); `company_url` not in
  `BLOCKED_COMPANIES`; `active`; and not stale (`(now - date_posted).days / 30 >= 2` is stale).
  Read the blocked list, the two stale thresholds and the earliest date from the repo's
  source files with regexes at run time so upstream changes flow through.
- **Self-check:** `README.md` contains `### Browse N Internship Roles by Category`; the
  computed open count must equal N for the same commit. On Oct 15, 2026, N = 1,892.
  Allowed differences: roles that crossed the 2-month stale line since the README was built
  (list their IDs), or a newest commit that's a listings update whose README rebuild hasn't
  landed (compare with the newest commit starting "Updating READMEs" and show a warning).
- Reference implementation: `reference/extract_summer.py`.

### 4.2 j-delaney/easy-application (old list)

- Default branch `master`, last commit Apr 16, 2018. 417 companies in `README.md`, in the
  table after `<!-- BEGIN DATA -->` (no end marker). Row regex:
  `^\|\s*\[(.+?)\]\((.+?)\)\s*\|\s*(.*?)\s*\|\s*$`. Names can contain commas.
  Links are company careers homepages, not postings; 80 are `http://`.
- **Seed data (all 417 verified, Oct 15, 2026):** `data/easy_application_companies.csv` (and
  `.json`). For each company: link status, the working link, a note, how it was checked
  (page load, site-restricted web search, or a documented acquisition), whether the company is
  hiring interns now (from Simplify data), its open Summer 2027 roles and how many are Easy
  apply, and any acquisition. Results: 101 `Works`, 156 `Moved - new link`,
  90 `Acquired or renamed - new link`, 9 `Acquired - no careers link found`,
  27 `Site up, no careers page`, 34 `Company gone`; 368 of 417 have a working link. Import it
  as-is; the live checker (§9.2) re-verifies every row with real HTTP checks on first install
  and weekly after that, since most rows were confirmed through search rather than a page load.
- Reference implementation of the Simplify cross-reference and the curated acquisitions list:
  `reference/easy_xref.py` (move `FALSE_MATCH` and `SUCCESSOR` into `data/successors.yaml`).

---

## 5. Easy apply vs Everything else

Classify every role by the system behind its application link.

| Section | Systems | Why |
|---|---|---|
| **Easy apply** | Greenhouse (incl. company pages with `gh_jid=` and `grnh.se` links), Lever, Ashby, Workable, SmartRecruiters, Rippling, BambooHR, JazzHR, Jobvite, Recruitee, Teamtailor, Breezy, Pinpoint | One page, no account, resume upload fills most fields; Simplify Copilot fills ~85–90% on Greenhouse, Lever and Ashby |
| **Everything else** | Workday, Oracle Cloud, iCIMS, SuccessFactors, Taleo, Eightfold, Avature, Paylocity, Jibe, and company-built careers sites | Usually needs an account per company and a multi-step form |

Detection: match the link's host (`greenhouse.io`, `lever.co`, `ashbyhq.com`,
`myworkdayjobs.com`, `oraclecloud.com`, `icims.com`, `smartrecruiters.com`, ...); for
company-hosted links, check for `gh_jid=` / `grnh.se`. Keep both system lists in
`config.yaml` so I can move a system between sections. Store `system`, `tier` and a one-line
`tier_reason` per role.

On Oct 15, 2026: **490 Easy apply** (Greenhouse 290, Ashby 74, SmartRecruiters 47, Lever 34,
others 45) and **1,402 Everything else** (Workday 827, company sites 223, Oracle 185, iCIMS 94,
others 73). Seed files: `data/roles_easy_apply.csv`, `data/roles_everything_else.csv`,
`data/roles_summer2027.json` (import for first launch; the sync replaces them with live data).

---

## 6. The app (interactive tracker)

A single-page app at `http://localhost:8765`, light and dark mode, usable at laptop width,
fast with 2,000+ rows (virtualized tables). Tell me in the README how to "Add to Dock" from
Safari so it opens like a Mac app.

### 6.1 Roles tab (the main view)

- Header: search box; filter chips for category, location (text match + "Remote"), "US only" (on by
  default: a role counts as US if any location is "City, ST", a state, or a US short form like NYC, SF or
  "Remote in USA"; it also limits Today, background prep and the ready list),
  degree (default: roles open to Bachelor's or with no degree listed), posted within
  (3 / 7 / 14 / 30 days), sponsorship, "Hide applied", "Hide skipped", "Only new".
  Counts update live ("Easy apply 212 · Everything else 618").
- **Section 1: Easy apply** (always first, expanded). **Section 2: Everything else**
  (collapsible). Same columns in both.
- Row: company, role, locations, posted (e.g. "3d ago", red after 6 weeks because the list
  drops roles at 2 months), category, system chip (Greenhouse, Workday, ...), `New` badge
  (first seen within 3 days), "On easy-application list" badge, priority stars (0–3),
  notes icon.
- Row actions:
  - **Apply**: opens the link in Chrome (Simplify Copilot autofills), opens the prep panel
    (§10) if prep exists, and starts a "Did you submit?" prompt the next time I return to
    the app (Yes → logs the application; Not yet → nothing).
  - **Mark applied**: logs it immediately (date = today, status Applied).
  - **Prep**: generates or opens the prep for this role.
  - **Skip**: hides it (undo in a "Skipped" filter).
- Default sort: newest first; I can sort by any column. Keyboard: `j`/`k` move, `o` open,
  `a` mark applied, `p` prep, `s` skip, `/` search.
- Closed roles (dropped from the list) disappear from both sections but stay in the
  database; if I'd starred or applied to one, it shows in a "Closed" filter.

### 6.2 My applications tab

- **Board view** (default): columns Applied → OA → Recruiter screen → Interview → Final round →
  Offer, plus a side lane for Rejected / Withdrawn / No response. Drag a card to change
  status; every change is logged with a timestamp.
- Card: company, role, Easy/Other chip, days since applied, OA deadline countdown, next step
  and date.
- **Table view**: all fields, sortable, editable inline.
- Fields: role link (or free text for roles not on any list), date applied, status, status
  date, resume version, cover letter (Y/N), referral, OA deadline, next step, next-step date,
  contact, notes, and a status history.
- Auto-flags: "Follow up?" after 21 days in Applied with no change; "OA due soon" within 3
  days of the deadline; "Gone quiet" after 30 days in any active stage.
- "Add application" button for roles from elsewhere (company, role, link).

### 6.3 Companies tab (the easy-application list)

- Grouped: **Hiring interns now** (with links to their open roles in the Roles tab),
  **Acquired or renamed** (new owner + its careers link + its open Summer 2027 roles),
  **Careers page, no internships listed**, **No careers page found**, **Company gone**.
- Each company: working careers link (one click), link status, last checked date, how it was
  checked, current application system and whether it's still Easy apply, notes, a "Watch"
  toggle (watched companies trigger an alert when they post a Summer 2027 role).
- Within each group, Easy-apply companies come first.

### 6.4 Today tab (daily digest)

New roles since my last visit (Easy apply first, then the rest), my starred roles that are
about to go stale, OA deadlines, follow-ups due, and any sync or link-check problems. Also sent
as a macOS notification with the headline ("14 new roles, 6 Easy apply").

### 6.5 Profile & answers tab

Forms for `profile/profile.yaml` and `profile/answers.yaml` (§11), with a "fields most forms
ask" checklist showing what's still empty. Upload resume PDF and transcript PDF here.

### 6.6 Stats strip

Applied this week, response rate, applications by stage, Easy vs Other split of my
applications.

---

## 7. Backend API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/roles` | Open roles with filters (`tier`, `category`, `q`, `posted_within`, `hide_applied`, ...) |
| PATCH | `/api/roles/{id}/state` | Priority, notes, skipped |
| POST | `/api/roles/{id}/open` | Open the link in Chrome and record that I opened it |
| GET/POST/PATCH | `/api/applications[/{id}]` | Create, update, change status (writes history) |
| GET | `/api/companies` | Easy-application companies with groups and links |
| GET | `/api/today` | Digest data |
| POST | `/api/sync` | Run a sync now (shows progress) |
| POST | `/api/prep/{role_id}` | Fetch questions and draft answers (§10) |
| GET/PUT | `/api/profile`, `/api/answers` | Read and save YAML |
| GET | `/api/status` | Last sync time, upstream commit, counts, errors |

---

## 8. Database (SQLite)

```sql
CREATE TABLE roles (
  id TEXT PRIMARY KEY, company TEXT, title TEXT, category TEXT, locations TEXT, terms TEXT,
  degrees TEXT, sponsorship TEXT, url TEXT, simplify_url TEXT, company_url TEXT, source TEXT,
  date_posted INTEGER, date_updated INTEGER, system TEXT, tier TEXT, tier_reason TEXT,
  on_easy_list INTEGER, is_open INTEGER, first_seen_at TEXT, last_seen_at TEXT, closed_at TEXT
);
CREATE TABLE role_state (role_id TEXT PRIMARY KEY, priority INTEGER, notes TEXT, skipped INTEGER,
  opened_at TEXT);
CREATE TABLE applications (
  id INTEGER PRIMARY KEY, role_id TEXT, company TEXT, title TEXT, url TEXT, tier TEXT,
  date_applied TEXT, status TEXT, status_date TEXT, resume_version TEXT, cover_letter INTEGER,
  referral TEXT, oa_deadline TEXT, next_step TEXT, next_step_date TEXT, contact TEXT, notes TEXT
);
CREATE TABLE application_events (id INTEGER PRIMARY KEY, application_id INTEGER,
  from_status TEXT, to_status TEXT, at TEXT, note TEXT);
CREATE TABLE companies (
  name TEXT PRIMARY KEY, link_2018 TEXT, location_2018 TEXT, link_status TEXT, working_link TEXT,
  link_note TEXT, checked_by TEXT, checked_at TEXT, hiring_status TEXT, summer2027_open INTEGER,
  summer2027_easy_apply INTEGER, open_any_term INTEGER, best_posting TEXT, best_posting_url TEXT,
  system_now TEXT, successor_note TEXT, successor_summer2027_open INTEGER, watch INTEGER, notes TEXT
);
CREATE TABLE link_checks (url TEXT PRIMARY KEY, checked_at TEXT, verdict TEXT, status_code INTEGER,
  final_url TEXT, redirect_chain TEXT, page_title TEXT, error TEXT, system_detected TEXT, board_token TEXT);
CREATE TABLE role_events (id INTEGER PRIMARY KEY, run_id INTEGER, role_id TEXT, event TEXT,
  detail TEXT, at TEXT);                         -- new / closed / reopened / changed
CREATE TABLE runs (id INTEGER PRIMARY KEY, kind TEXT, started_at TEXT, finished_at TEXT,
  upstream_sha TEXT, upstream_time TEXT, readme_count INTEGER, computed_count INTEGER, ok INTEGER, notes TEXT);
CREATE TABLE prep (role_id TEXT PRIMARY KEY, created_at TEXT, model TEXT, questions_json TEXT,
  drafts_json TEXT, missing_json TEXT);
CREATE TABLE ats_cache (system TEXT, token TEXT, fetched_at TEXT, http_status INTEGER,
  body TEXT, PRIMARY KEY (system, token));
```

Use simple numbered SQL migrations. Back up the database daily to `data/backups/` (keep 30).

---

## 9. Automation

### 9.1 Sync (`intern sync`, runs at 8:00 and 18:00, and from the app's Sync button)

Fast-forward the fork → load and validate `listings.json` → filter (§4.1) → classify (§5) →
upsert `roles` → write `role_events` (new / closed / reopened / changed) → refresh company
hiring counts → write `runs` → send the notification if there are new roles that pass my
filters.

### 9.2 Easy-application verification (`intern verify-easy`, weekly, and on first install)

For every company:
1. Load the current working link (or the 2018 link if none). `http://` links: try `https://`
   first. Follow redirects manually (max 10), record each hop, timeouts 10 s connect / 20 s
   read, one retry.
2. Verdict: `OK` (2xx, same site), `MOVED` (2xx on a different domain), `CAREERS_ON_ATS`
   (ends on Greenhouse/Lever/Ashby/Workday/...), `NOT_FOUND` (404/410), `BLOCKED`
   (401/403/429/999 or a bot-check page; means "check by hand", not dead), `PARKED`
   (domain-for-sale page), `DEAD` (DNS, connection or TLS failure), `TIMEOUT`, `ERROR`.
3. If the link is `NOT_FOUND`, `DEAD` or `PARKED`, find a replacement automatically, in order:
   the company's own job board from Simplify data → its ATS board (try the board token from
   the old URL or the company name on the Greenhouse/Lever/Ashby APIs, §9.3) → its successor's
   careers page from `successors.yaml` → the Claude API with its web search tool, asked for the
   official careers page of the same company (accept only a link on the company's or
   successor's own domain or a known ATS; check the docs at docs.claude.com for the current
   tool name). Re-check whatever it finds.
4. If nothing works, mark `Company gone` (or `Site up, no careers page`) and list it in the
   Today tab once. Never ask me to verify by hand unless the result is `BLOCKED`.
5. Detect the application system on the final page (links, iframes, scripts) and call that
   system's public jobs API to count open internships, so companies outside Simplify's data
   can still show "Hiring interns now".

### 9.3 Public job-board APIs (no auth)

| System | Endpoint |
|---|---|
| Greenhouse | `GET https://boards-api.greenhouse.io/v1/boards/{token}/jobs` (`?content=true` for descriptions); one job with its form: `/jobs/{job_id}?questions=true` |
| Lever | `GET https://api.lever.co/v0/postings/{token}?mode=json` (EU: `api.eu.lever.co`); page with `skip`/`limit` |
| Ashby | `GET https://api.ashbyhq.com/posting-api/job-board/{token}`; drop jobs with `isListed: false` |
| Workday | `POST https://{tenant}.wd{N}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs`, body `{"appliedFacets":{},"limit":20,"offset":0,"searchText":"intern"}`, header `Accept-Language: en-US`. `limit` above 20 returns an empty list with HTTP 200, so page by 20 until `offset >= total`. Undocumented; never fail a run on it |
| Workable | `GET https://www.workable.com/api/accounts/{token}?details=true` |
| Recruitee | `GET https://{company}.recruitee.com/api/offers/` |

Internship filter: title matches `(?i)\b(intern(ship)?|co-?op|summer 20(26|27)|student)\b` and
not `(?i)\binternal\b`. Verify each endpoint once against a live company and save the response
as a test fixture. Cache responses 6 hours.

### 9.4 Background jobs (`intern schedule install|uninstall|status`)

LaunchAgents in `~/Library/LaunchAgents/`:
- `com.internship-autopilot.server`: keeps the web server running (`KeepAlive`), logs to `logs/`.
- `com.internship-autopilot.sync`: `intern sync` at the times in `config.schedule` (default
  08:00 and 18:00); launchd runs a missed job when the Mac wakes.
- `com.internship-autopilot.verify`: `intern verify-easy` weekly (Sunday 09:00).
- `com.internship-autopilot.backup`: daily database backup.
Install with `launchctl bootstrap gui/$(id -u) <plist>`, remove with `bootout`.

---

## 10. Applying + prep

**Flow (until §15 is built):** I press Apply → Chrome opens the posting → the app's prep panel
shows the form's fields copied from my profile and the custom questions with drafted answers to
copy → I review everything and submit → the app asks "Did you submit?" when I come back → Yes
logs it to My applications. Once the extension (§15) exists, it fills the form from the same
prep instead of me copying, and it notices the confirmation page itself.

**Prep (`/api/prep/{role_id}`):**
1. Collect the job description and the form's questions:
   - Greenhouse: `/jobs/{id}?questions=true` (questions with labels, required flags, field
     types such as `input_text`, `textarea`, `input_file`, `multi_value_single_select`, option
     values, plus location, compliance and demographic blocks).
   - Lever: parse the posting's `/apply` page (server-rendered; build the selector from a saved
     fixture).
   - Ashby, Workday and others: questions need an account or JavaScript; show the standard
     field checklist (§11) instead.
2. Collect company context for tailoring: the posting's own description (team, product,
   responsibilities, "about us" section) plus one page from the company's site (its About or
   mission page, fetched once and cached 30 days). Save the key facts as a short list with the
   source URL for each.
3. Classify each question: **standard** (a fact field such as name, school, GPA, graduation
   date, work authorization, sponsorship, EEO; copy the exact profile value, never reworded),
   **known** (matches a saved answer; keyword rules first, then the classify model choosing a
   key or `none`), **new**.
4. **Tailor every free-text answer to this company and role, including known ones.** A saved
   answer is raw material (my facts, stories and voice), never final text. For each question,
   the draft model writes a fresh answer that:
   - answers the exact wording of this form's question (not the generic version);
   - picks the experiences and projects from my profile that best match this job description;
   - names specific things about this company and team taken from step 2's facts (product,
     mission, the team's work), never generic praise and never claims that aren't in those
     facts;
   - fits this field's character limit (or 1,000 default), first person, plain and specific.
   Show next to each draft which saved answer and which company facts it used, so I can check
   it. Mark every draft `[REVIEW]`. Two drafts for different companies must not be the same
   text: flag any draft that is more than 60% identical to one I submitted before.
5. Also list 3–6 resume bullets **selected and reordered** from my profile for this job (no
   rewritten facts) and job-description keywords missing from my resume.
6. Save to `prep`, show in the panel with one-click copy per answer and a "Regenerate"
   button (optionally with a note, e.g. "mention my robotics project").

Models: `claude-sonnet-5-5` for drafting, `claude-haiku-5-5` for classification, both set in
`config.yaml` (confirm current model IDs at docs.claude.com). API key in `.env` as
`ANTHROPIC_API_KEY`.

---

## 11. Profile and answers (what forms ask)

From research on Greenhouse, Lever and Workday internship forms, these come up on almost every
application; the profile must hold all of them:

- **Contact:** first, last and preferred name; email; phone; city, state, country; LinkedIn,
  GitHub, portfolio.
- **Education:** school, degree, major/minor, start and graduation month/year, GPA and scale,
  relevant coursework.
- **Eligibility (often disqualifying if wrong):** authorized to work in the US; need
  sponsorship now or in the future; willing to relocate; onsite OK; available terms and dates.
- **Documents:** resume PDF, unofficial transcript PDF, optional cover letter.
- **Experience and projects:** same facts as the resume (company, title, dates, bullets).
- **Short answers** (`answers.yaml`): raw material the drafts are tailored from, not
  answers to paste: what I care about in a company and why (for "why us" questions),
  something not on my resume, my proudest project, what makes me unique, how I heard about
  the role. Plain notes are fine; the app rewrites them for each company and question (§10).
- **Preferences some forms ask:** role ranking, tech-stack interests, top languages.
- **Voluntary EEO:** gender, race/ethnicity, veteran, disability; blank means
  "Decline to answer".
- Quant firms also ask for GPA scale, transcripts and sometimes test scores; design roles
  want a portfolio; many large companies send an online assessment after applying (track its
  deadline in My applications).

---

## 12. Build phases

Each phase ends with tests passing, a short demo (commands run and screenshots for UI phases),
and a stop.

**Phase 0: Setup.** Private repo at `~/internship-autopilot`, `uv` project, frontend scaffold,
`config.yaml`, `.gitignore` (`sources/`, `profile/`, `data/*.db`, `data/backups/`, `prep/`,
`logs/`, `.env`). Clone both forks into `sources/` with their `upstream` remotes (§3). Re-check
§4's facts against the repos and report differences.
*Accept:* `uv run intern --help` works; `npm run build` works; `git -C
sources/Summer2027-Internships remote -v` shows my fork as `origin` and SimplifyJobs as
`upstream` (same check for easy-application with j-delaney); facts report shown.

**Phase 1: Data.** Database and migrations, `intern sync`, classification (§5), seed import of
`data/*.csv|json`, role events.
*Accept:* computed open count equals the README count (§4.1); Easy/Other counts printed by
system; second sync shows zero events; a two-snapshot fixture produces the right
new/closed/reopened events.

**Phase 2: Roles tab.** API (§7) and the Roles tab with both sections, filters, search,
sorting, priority, skip, Apply (opens Chrome), Mark applied.
*Accept:* Playwright test: Easy apply section renders above Everything else; filters change
counts; Mark applied removes the row when "Hide applied" is on and creates an application;
2,000 rows scroll smoothly.

**Phase 3: My applications.** Board and table views, drag to change status with history, add
application for outside roles, auto-flags, stats strip.
*Accept:* drag test updates status and writes an event; flags appear for seeded old
applications.

**Phase 4: Companies + verification.** Companies tab, `intern verify-easy` with the full
replacement chain (§9.2), ATS APIs (§9.3).
*Accept:* all 417 companies have a link status and checked date from a real HTTP check; every
`NOT_FOUND`/`DEAD` link either has a replacement or is marked gone with a reason; a report lists
every row where the live check disagrees with the seed file; rerun within 24 hours uses the
cache.

**Phase 5: Automation.** LaunchAgents (§9.4), notifications, Today tab, backups.
*Accept:* `launchctl print gui/$(id -u)/com.internship-autopilot.sync` shows the job; the server
survives a logout/login; a forced sync with new fixture roles produces a notification and a
Today entry.

**Phase 6: Prep.** Profile & answers tab, question fetch, classification, drafting, prep panel
next to Apply, "Did you submit?" prompt.
*Accept:* with a saved Greenhouse fixture every required question appears; eligibility answers
come from the profile; no draft exceeds its limit; a missing fact yields
`[NEEDS YOUR INPUT]` (API mocked in tests). Run prep for two real postings from different
companies with the same "why us" question and show me both drafts: each must cite that
company's facts with sources, and they must not share the same text.

**Phase 7 (optional).**
- Email status suggestions: Gmail read-only scope; recognize confirmations, OA invites,
  interview requests and rejections from ATS senders and company domains; *suggest* status
  changes in the Today tab for one-click approval; never send email.
- Phone access: Tailscale to reach the Mac, or deploy to Railway with a login.
- Resume variants: pick bullets per role and export a PDF from a template.
  *Built (Oct 28, 2026):* `resumes.py` renders one resume per role category (Software, Data / AI / ML,
  Product, Quant, Hardware, plus Default) from `profile.yaml` through `templates/resume.html`, printed by
  headless Chrome into `profile/resumes/generated/`. Each variant keeps its section order and the bullets
  it leaves off in `resume_layouts`; entries use `in_resumes` (shared with prep's bullet suggestions).
  Text is copied word for word, never reworded. Experience entries carry a `section` heading (e.g.
  Leadership); `education.other` lists other schools. A built resume is sent only after **Use**; an
  uploaded PDF stays in use until then. Saving the profile rebuilds built resumes that are in use.
  *Six resume types (Nov 16, 2026):* SWE, AI / ML, Product / TPM, Security & Identity, Platform
  Engineering and Fintech / Banks. `profile.resume_choice` picks one per role: the title first (security,
  product/program management, platform/infra/cloud/SRE, AI/ML/data), then the company (banks, trading firms,
  payments, fintech; not insurance), then the list category, else SWE; a type with no file falls back to the
  next. `role_state.resume_variant` overrides it per role (prep panel "Use instead"); the extension uploads
  whatever the chooser returns.

**Phases 8–11: our own autofill extension and apply sessions (§15).** Same rules as every
phase: tests pass, demo, then continue. None of these phases ever clicks Submit or Next.

**Phase 8: Secure local API + extension foundation + Greenhouse and Lever.** Pairing token and
origin checks (§15.2), `/api/ext/*` endpoints, the extension skeleton (service worker, side
panel, fill engine), the Greenhouse and Lever adapters, confirmation-page detection.
*Accept:* every `/api/*` request without the token or from another origin is rejected (pytest);
with the extension loaded into Playwright's Chromium against saved Greenhouse (hosted and
embedded on a company site) and Lever form fixtures, every field prep can answer is filled with
exactly the prep value, the right resume PDF is attached, unanswerable fields are highlighted
and listed in the side panel, password fields are untouched, and an instrumented Submit button
records zero clicks; loading the fixture's confirmation page logs the application with the
answers that were on the form. Live demo: open a real Greenhouse posting from the app and show
the filled form (not submitted).

**Phase 9: Ashby, SmartRecruiters, the rest of Easy apply, and the generic filler.** Adapters for
Ashby, SmartRecruiters, Workable, Rippling, JazzHR, Jobvite, BambooHR, Recruitee, Teamtailor and
Breezy (captured fixtures first); the generic label-matching filler for any other site, run only
when I click the extension's button.
*Accept:* the Phase 8 checks pass on a saved form for each adapter; a coverage report shows, per
system, the share of open roles whose form the extension fills completely, partly, or not at
all (measured on saved forms, never by submitting).

**Phase 10: Apply sessions and auto-prep.** Queue, background prep with a daily budget, the
apply-session flow, Today and notification changes (§15.6).
*Accept:* a sync with new fixture roles that match my filters prepares them in the background
within the budget and the notification says how many are ready; starting a session with three
fixture roles opens the first, and logging a confirmation opens the next; the budget stops
background prep at the limit and says so in Today; the 60% similarity check compares against
the answers actually submitted.

**Phase 11: Workday.** Per-page Workday adapter (§15.5) with sign-in detection and a list of
tenants I have accounts with (names only, never passwords).
*Accept:* on saved fixtures of each Workday page (My Information, My Experience, Application
Questions, Voluntary Disclosures, Self Identify) the fields are filled and the Next/Save and
Continue button records zero clicks; the sign-in and create-account pages are detected and
left alone with a "Sign in yourself" message.

---

## 13. Files in this folder

| Path | What |
|---|---|
| `SPEC.md` | This document |
| `CLAUDE.md` | Standing rules for Claude Code |
| `data/roles_easy_apply.csv` | 490 open Easy apply roles (Oct 15, 2026) |
| `data/roles_everything_else.csv` | 1,402 other open roles |
| `data/roles_summer2027.json` | All 1,892 with system, tier and reason |
| `data/easy_application_companies.csv` / `.json` | All 417 old-list companies with link status, working link and hiring status |
| `reference/extract_summer.py` | The README filter logic |
| `reference/easy_xref.py` | Simplify cross-reference, false matches, acquisitions |
| `reference/split_easy.py` | Easy apply vs Everything else classification |
| `reference/merge_easy.py` | How the companies seed file was assembled |
| `extension/` | The Autopilot Fill Chrome extension (§15; built from Phase 8) |

---

## 14. Kickoff prompt for Claude Code

Paste this as the first message in Claude Code, opened in `~/internship-autopilot`:

> Read CLAUDE.md and SPEC.md fully; this is the whole plan for Internship Autopilot. Start
> with Phase 0 only: set up the repo and scaffolds in this folder. The two sources are my
> forks of **SimplifyJobs/Summer2027-Internships** and **j-delaney/easy-application**. Clone
> them into `sources/Summer2027-Internships` and `sources/easy-application` inside this folder
> and add the `upstream` remotes, exactly as SPEC §3 says (get my GitHub username from `gh`, or
> ask me for it once). Don't look at, use or change anything outside this folder; in
> particular, ignore `~/summer-2027-internships`, which isn't mine. Re-check the facts in
> SPEC §4 against the repos, show me the results, and stop.

After that, one message per phase: "Build Phase N as specified, run its acceptance checks,
show me the results, and stop."

---

## 15. Our own autofill extension and apply sessions

**Why:** Simplify Copilot's AI features are paid, and copying its code would break its terms. The
app already has everything an autofill needs (profile, resumes, saved answers, per-role prep),
so the missing piece is a small Chrome extension that puts that prep into the form. It's loaded
with **Load unpacked** (Developer mode) from `extension/`, never published to the Chrome Web
Store, and talks only to `http://127.0.0.1:8765`.

**End to end, what's automated and what stays mine:**

| Step | Who |
|---|---|
| Find roles, classify Easy apply, notify me (§9) | App |
| Prepare each new matching role in the background: questions, company facts, drafts, resume choice (§15.6) | App |
| Open the next role in an apply session | App |
| Fill every field it can, attach the resume, paste drafts, highlight what it couldn't fill | Extension |
| Sign in, create accounts, CAPTCHAs, email codes | **Me** |
| Review every field and draft; edit anything marked `[REVIEW]` or `[NEEDS YOUR INPUT]` | **Me** |
| Click Next on each page and Submit at the end | **Me** |
| Detect the confirmation page, log the application with the answers I sent and the resume used | Extension + app |
| Open the next role in the session | App |
| Track status changes from email (optional Phase 7) | App suggests, I approve |

### 15.1 Parts

- **Extension (Manifest V3, TypeScript, built with Vite into `extension/dist/`):** a service
  worker (the only part that talks to the app), content scripts (one adapter per application
  system plus the generic filler), and a Chrome side panel (role, fill status per field, drafts
  with copy buttons, "Fill again", "Skip this role", "Next role"). The manifest has a fixed
  `key` so the extension ID never changes. Host permissions list only the ATS domains from §5;
  company sites get access only through `activeTab` when I click the extension's button.
- **App:** new `/api/ext/*` endpoints, a background prep queue, apply sessions, and a Settings
  card to pair the extension and set the prep budget.
- **One source of truth for answers:** the extension reads the fields on the page and sends
  them to the app, and the app decides every value using the same Python code as prep
  (`standard_answer`, the §10 rules, the drafts). The extension never decides an answer.

### 15.2 Securing the local API (first, before any profile data leaves the app)

Today any website I visit can send requests to `127.0.0.1:8765`. Before the extension exists:
- Generate a random token on first run and store it in `data/` (gitignored; the token never
  goes into git or logs). The web UI gets it in a same-origin `HttpOnly` cookie; the extension
  gets it once through pairing (I copy a code from the app's Settings into the extension's
  setup page).
- Reject every `/api/*` request that has neither the cookie nor the token header. Also reject
  any request whose `Origin` is neither the app nor the extension's fixed ID, and answer
  Chrome's Private Network Access preflight only for the extension.
- CORS allows only `chrome-extension://<fixed id>`.

### 15.3 Endpoints

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/ext/pair` | Exchange the pairing code for the token |
| GET | `/api/ext/match?url=` | Which role is this page? Matches on the normalized URL, the ATS job ID (Greenhouse `gh_jid`/token, Lever posting ID, Ashby job ID, Workday req ID), and the role I opened in the last 30 minutes; returns the role, or a short list to pick from |
| POST | `/api/ext/plan` | Body: the fields found on the page (label, type, required, options, field key). Returns a value for each one with its source (`profile`, `eligibility`, `draft`, `resume`) and its status (`fill`, `review`, `needs_input`, `skip`), running prep first if there isn't one yet |
| GET | `/api/ext/file/{kind}` | The resume variant, transcript or cover letter PDF for this role |
| POST | `/api/ext/submitted` | Confirmation page seen: role ID, final field values, page URL. Creates or updates the application (status Applied) and stores the answers I actually sent |
| GET/POST | `/api/sessions`, `/api/sessions/{id}/next` | Apply sessions (§15.6) |

New table `application_answers (application_id, label, value, source)` (migration 0003), so the
60% similarity check compares against what I actually submitted, not the draft.

### 15.4 The fill engine (content script)

1. **Find fields:** resolve each input's label from `<label for>`, `aria-labelledby`,
   `aria-label`, fieldset legends or nearby text, plus adapter-specific keys (Greenhouse
   question IDs, Lever `cards[...]` names, Workday `data-automation-id`).
2. **Ask the app** (`/api/ext/plan`) for the values.
3. **Fill like a person would, so React forms register it:** set values through the native
   setter and dispatch `input`/`change`/`blur`; open custom dropdowns and click the matching
   option; tick radios and checkboxes; attach PDFs to file inputs through `DataTransfer`;
   enter dates in the form's own format.
4. **Never touch:** buttons of any kind (Submit, Next, Save and Continue, Apply), password
   fields, CAPTCHA frames, account sign-up forms, email verification code fields. Adapters only
   have "fill field" actions. The single exception is a Workday dropdown (a
   `button[aria-haspopup=listbox]` inside a form field): the extension opens it only to choose the
   matching option, and a guard refuses any button whose id or container says next, continue, save,
   submit, apply, back, sign in or create account. If no option matches, it closes the list and
   lists the field for me.
5. **Show what happened:** green outline = filled from the profile, amber = draft to review,
   red = needs me; the side panel lists the amber and red ones with jump links.
6. **Re-fill on change:** watch for fields that appear later (conditional questions, the next
   page I moved to) and fill only new, empty fields. Never overwrite something I typed.
7. **Notice submission without causing it:** recognize each system's confirmation page or
   message (built from saved fixtures). Before that, passively record the field values when the
   form's own submit event fires, and send them with `/api/ext/submitted`.

### 15.5 Adapters, in build order (open-role counts from Oct 17, 2026)

| Phase | System | Open roles | Notes |
|---|---|---|---|
| 8 | Greenhouse | 286 | Hosted boards and the `job_app` embed iframe on company sites; questions already parsed by prep |
| 8 | Lever | 33 | `/apply` page; already parsed by prep |
| 9 | Ashby | 72 | Single-page app; capture the form from the live page |
| 9 | SmartRecruiters | 48 | One-click apply flow |
| 9 | Other Easy apply systems | ~60 | Workable, Rippling, JazzHR, Jobvite, BambooHR, Recruitee, Teamtailor, Breezy |
| 9 | Generic filler | – | Label matching on any page, only when I click the button |
| 11 | Workday | 764 | Accounts per company, so I sign in; one page at a time, filled when it loads, and I click Save and Continue. Correct the fields Workday's resume parsing filled wrong, only where they differ from my profile |

iCIMS, Oracle Cloud, SuccessFactors and Taleo get the generic filler only, unless a later
coverage report (Phase 9) shows a dedicated adapter would be worth building.

What Phase 9 found (`npm run coverage`, `logs/reports/fill-coverage-<date>.md`):
- Ashby draws Yes/No questions as two buttons over a hidden checkbox; the extension sets the
  checkbox (checked = Yes, then unchecked = No) and never touches the buttons.
- SmartRecruiters and Workable block automated browsers (HTTP 403 / Cloudflare), so no saved form
  or live measurement is possible for them; in Chrome the generic filler runs there. Nothing is done
  to get around bot protection.
- Rippling, BambooHR, Jobvite and Pinpoint show the form after their own Apply button, which I press;
  the extension waits for the form as long as the page is open.

Phase 11 (Workday) status: every application step is behind a per-company login, and accounts are
mine to create, so real step pages can't be saved without me. Built and tested: the account-page guard
on J&J's real sign-in page (nothing filled, honeypot untouched), text/file/radio filling on each step as
it opens, Workday dropdowns (drawn as buttons) opened to choose the matching option (empty ones only; when no
option matches, listed as "Choose X"), the list of
Workday sites I've signed in to, and the side panel's **Save this form**, which writes the current
page without values to `logs/captures/`. Step tests use pages written from Workday's markup
conventions until real captures replace them.

### 15.6 Apply sessions and auto-prep

- **Auto-prep after each sync:** new open roles that pass my saved filters get prep in the
  background, Easy apply first, then newest first. Budget in `config.yaml`
  (`prep.auto.max_per_day`, default 15). The notification and Today say "N roles ready to
  apply". Without an API key, auto-prep still copies the standard fields.
- **Apply session:** in the Roles tab I pick roles, or press "Start session" on Today's ready
  list. The app opens the first role, and the extension fills it. When the confirmation page
  is detected, the side panel shows "Logged ✓ · Next role (3 left)". I click it to open the
  next one, or "Skip" to move on without applying.
- **Logging:** the extension's confirmation detection replaces the "Did you submit?" prompt
  for the systems it supports. The prompt stays for everything else.

### 15.7 Testing

- Capture each form once with `extension/scripts/capture-forms.mjs`: Playwright records the page and
  its assets as a HAR in `tests/fixtures/forms/`, plus the type-to-search lookups for the fictional
  test person. It's read-only: it never fills or submits anything, and saved copies contain no
  personal data.
- Playwright loads the built extension into Chromium (`--load-extension`) against a local fixture
  server and a test app instance (the `.e2e/` profile is the fictional test person). For each
  fixture it checks the filled values, the attached file, the highlighted fields, untouched
  passwords and zero clicks on any button (a test listener on every button fails the test), except
  the Workday dropdowns it chose an option in; Save and Continue is never clicked.
- Fill logic that doesn't depend on a page (label resolution, value formatting, matching)
  gets Vitest unit tests; the matching rules in `/api/ext/plan` get pytest tests.
