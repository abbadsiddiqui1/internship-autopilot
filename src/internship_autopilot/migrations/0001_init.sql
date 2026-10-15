-- SPEC §8. List columns (locations, terms, degrees) hold JSON arrays.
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
  detail TEXT, at TEXT);
CREATE TABLE runs (id INTEGER PRIMARY KEY, kind TEXT, started_at TEXT, finished_at TEXT,
  upstream_sha TEXT, upstream_time TEXT, readme_count INTEGER, computed_count INTEGER, ok INTEGER, notes TEXT);
CREATE TABLE prep (role_id TEXT PRIMARY KEY, created_at TEXT, model TEXT, questions_json TEXT,
  drafts_json TEXT, missing_json TEXT);
CREATE TABLE ats_cache (system TEXT, token TEXT, fetched_at TEXT, http_status INTEGER,
  body TEXT, PRIMARY KEY (system, token));

CREATE INDEX roles_open_tier ON roles (is_open, tier);
CREATE INDEX role_events_run ON role_events (run_id);
CREATE INDEX role_events_role ON role_events (role_id);
CREATE INDEX applications_role ON applications (role_id);
CREATE INDEX application_events_app ON application_events (application_id);
