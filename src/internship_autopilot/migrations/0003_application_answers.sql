-- Phase 8: the answers that were on the form when I submitted (recorded by the extension after the
-- confirmation page), so similarity checks compare against what I actually sent (SPEC §15.3).
CREATE TABLE application_answers (
  id INTEGER PRIMARY KEY, application_id INTEGER NOT NULL, key TEXT, label TEXT, value TEXT, source TEXT, at TEXT
);
CREATE INDEX application_answers_app ON application_answers (application_id);
