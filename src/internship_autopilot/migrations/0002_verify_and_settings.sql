-- Phase 4: what the live check found on each company's careers page (SPEC §9.2 step 5),
-- and problems to show once in the Today tab (step 4).
ALTER TABLE companies ADD COLUMN verdict TEXT;
ALTER TABLE companies ADD COLUMN ats_system TEXT;
ALTER TABLE companies ADD COLUMN ats_token TEXT;
ALTER TABLE companies ADD COLUMN ats_interns_open INTEGER;
ALTER TABLE companies ADD COLUMN ats_intern_titles TEXT;
ALTER TABLE companies ADD COLUMN problem TEXT;
ALTER TABLE companies ADD COLUMN problem_reported_at TEXT;

-- Phase 5: small key/value settings (saved Roles filters for notifications, last Today visit).
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT);
