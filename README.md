# Internship Autopilot

A private Mac app that collects Summer 2027 internships from two GitHub lists, shows Easy apply
roles first, and tracks applications. The full plan is `SPEC.md`; standing rules are in
`CLAUDE.md`.

## Setup

```sh
brew install uv node
uv sync                          # Python 3.12 backend
(cd frontend && npm install && npm run build)
```

The two source lists are separate git clones under `sources/` (gitignored), each with an
`upstream` remote (pushes to `upstream` are disabled):

- `sources/Summer2027-Internships`: fork of SimplifyJobs/Summer2027-Internships (`dev`)
- `sources/easy-application`: fork of j-delaney/easy-application (`master`)

## Commands

- `uv run intern --help`
- `uv run pytest`, `cd frontend && npm test`
