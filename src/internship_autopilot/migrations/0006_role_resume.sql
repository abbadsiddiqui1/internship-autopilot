-- Resume per role (README "Resumes"): my choice of resume type for one role, overriding the chooser.
ALTER TABLE role_state ADD COLUMN resume_variant TEXT;
