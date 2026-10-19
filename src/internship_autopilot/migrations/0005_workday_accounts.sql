-- Phase 11 (SPEC §15.5): Workday sites I've signed in to (each company is its own account).
-- Names only: the app never stores or sees passwords.
CREATE TABLE workday_accounts (
  host TEXT NOT NULL, tenant TEXT NOT NULL, company TEXT, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,
  PRIMARY KEY (host, tenant)
);
