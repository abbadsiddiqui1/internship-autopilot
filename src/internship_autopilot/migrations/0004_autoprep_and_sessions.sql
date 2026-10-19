-- Phase 10 (SPEC §15.6): roles waiting for background prep, and apply sessions.
CREATE TABLE prep_queue (
  role_id TEXT PRIMARY KEY, queued_at TEXT NOT NULL, status TEXT NOT NULL,  -- queued | done | error
  finished_at TEXT, error TEXT
);
CREATE TABLE apply_sessions (
  id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  role_ids TEXT NOT NULL,           -- JSON list, in order
  position INTEGER NOT NULL DEFAULT 0,
  outcomes TEXT NOT NULL DEFAULT '{}',  -- JSON {role_id: applied | skipped}
  status TEXT NOT NULL              -- active | done | stopped
);
