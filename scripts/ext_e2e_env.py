"""Build .e2e-ext/: a throwaway app instance for the extension's Playwright tests (SPEC §15.7).

A fictional test person (no real personal data), the two roles whose saved forms are replayed
(Together AI on Greenhouse, Waabi on Lever), fake resume PDFs, and finished prep for both roles so the
test server never calls the network or the Claude API."""
import json
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from internship_autopilot import profile  # noqa: E402
from internship_autopilot.config import load_config  # noqa: E402
from internship_autopilot.db import connect, now_iso  # noqa: E402
from internship_autopilot.prep import Posting, parse_lever_apply, run_prep  # noqa: E402

E2E = ROOT / ".e2e-ext"
PORT = 8767
FORMS = ROOT / "tests" / "fixtures" / "forms"

PERSON = {
    "contact": {"first_name": "Test", "last_name": "Person", "preferred_name": "", "email": "test.person@example.com",
                "phone": "(512) 555-0100", "city": "Austin", "state": "TX", "country": "United States",
                "linkedin": "https://www.linkedin.com/in/test-person", "github": "https://github.com/test-person",
                "portfolio": ""},
    "education": {"school": "University of Texas at Austin", "degree": "Bachelor of Science", "major": "Computer Science",
                  "minor": "", "class_standing": "Junior", "start_month": "08", "start_year": "2025",
                  "graduation_month": "05", "graduation_year": "2028", "gpa": "3.7", "gpa_scale": "4.0", "coursework": []},
    "eligibility": {"authorized_to_work_us": True, "needs_sponsorship_now": False, "needs_sponsorship_future": False,
                    "us_person_status": "US Citizen", "age_18_or_over": True, "willing_to_relocate": True,
                    "onsite_ok": True, "available_terms": ["Summer 2027"], "available_from": "", "available_to": ""},
    "documents": {"resume": "profile/resume.pdf", "resumes": {"software": "profile/resumes/software.pdf"},
                  "transcript": "", "cover_letter": ""},
    "current_company": "Campus Robotics Lab",
    "experience": [{"company": "Campus Robotics Lab", "title": "Research Assistant",
                    "bullets": ["Built a telemetry dashboard in Python"], "in_resumes": []}],
    "projects": [], "skills": {"languages": ["Python", "C++"]},
    "preferences": {"role_ranking": [], "tech_interests": [], "top_languages": []},
    "eeo": {"gender": "", "race_ethnicity": "", "hispanic_latino": "", "veteran": "", "disability": ""},
}
ROLES = [
    ("e2e-together", "Together AI", "Software Engineer Intern", "Software Engineering",
     "https://job-boards.greenhouse.io/togetherai/jobs/5267198007", "Greenhouse"),
    ("e2e-waabi", "Waabi", "Software Engineering Intern", "Software Engineering",
     "https://jobs.lever.co/waabi/480d9d41-33d0-429a-8883-7f9ec305a30f/apply", "Lever"),
    ("e2e-abridge", "Abridge", "Software Engineering Intern", "Software Engineering",
     "https://jobs.ashbyhq.com/abridge/aab11857-7ed3-4fc5-aab3-35256601117e/application?embed=true", "Ashby"),
    ("e2e-overland", "Overland AI", "Software Engineering Intern", "Software Engineering",
     "https://ats.rippling.com/overland-ai/jobs/37dd9f44-cdb1-4e2e-98c5-800b9b8cb40e", "Rippling"),
    ("e2e-healthpeak", "Healthpeak Properties", "Forward Deployed Software Engineer Internship", "Software Engineering",
     "https://healthpeak.applytojob.com/apply/ss4v1Qi95q/Forward-Deployed-Software-Engineer-Internship", "JazzHR"),
]


class FixedDrafts:
    """Stands in for the Claude layer: fixed, recognizable drafts."""
    model = "e2e-fixed"

    def extract_facts(self, company, texts):
        return [{"fact": f"{company} builds self-driving trucks", "source": texts[0][0]}] if texts else []

    def classify(self, question, keys):
        return "why_company" if "interested" in question.lower() else None

    def draft(self, request):
        return {"answer": f"E2E draft for {request['company']}: {request['question'][:40]}", "used_fact_ids": [0]}

    def pick_bullets(self, job, bullets):
        return [0]

    def keywords(self, job):
        return ["Python"]


def main() -> None:
    shutil.rmtree(E2E, ignore_errors=True)
    E2E.mkdir()
    raw = yaml.safe_load((ROOT / "config.yaml").read_text())
    raw.update({"simplify_repo": "../sources/Summer2027-Internships", "easy_repo": "../sources/easy-application",
                "seed_dir": "../data", "successors": "../data/successors.yaml", "database": "autopilot.db",
                "backups_dir": "backups", "profile_dir": "profile", "prep_dir": "prep", "logs_dir": "logs",
                # "Opening" a role appends its URL to opened.log, so tests can see what the app opened.
                "open_command": ["sh", "-c", 'echo "$1" >> "$0"', str(E2E / "opened.log"), "{url}"],
                "notify_command": ["true"]})
    raw["server"] = {"host": "127.0.0.1", "port": PORT}
    (E2E / "config.yaml").write_text(yaml.safe_dump(raw, sort_keys=False))
    cfg = load_config(E2E / "config.yaml")

    profile.save_profile(cfg, PERSON)
    profile.save_answers(cfg, {"why_company": "I like teams that ship real robots.", "how_heard": "Company careers page"})
    (E2E / "profile" / "resumes").mkdir(parents=True, exist_ok=True)
    (E2E / "profile" / "resumes" / "software.pdf").write_bytes(b"%PDF-1.4\n% Test Person software resume\n%%EOF\n")
    (E2E / "profile" / "resume.pdf").write_bytes(b"%PDF-1.4\n% Test Person resume\n%%EOF\n")

    conn = connect(cfg.path("database"))
    now = datetime.now(UTC)
    ts = int(now.timestamp())
    for rid, company, title, category, url, system in ROLES:
        conn.execute(
            """INSERT INTO roles (id, company, title, category, locations, terms, degrees, sponsorship, url, simplify_url,
                 company_url, source, date_posted, date_updated, system, tier, tier_reason, on_easy_list, is_open,
                 first_seen_at, last_seen_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (rid, company, title, category, json.dumps(["San Francisco, CA"]), json.dumps(["Summer 2027"]),
             json.dumps(["Bachelor's"]), "Other", url, "", "", "Simplify", ts, ts, system, "Easy apply",
             "One page, no account", 0, 1, now_iso(now), now_iso(now)))
    roles = {r[0]: {"id": r[0], "company": r[1], "title": r[2], "category": r[3], "url": r[4], "system": r[5]} for r in ROLES}
    waabi = roles.pop("e2e-waabi")
    for role in roles.values():  # finished prep with no free-text drafts: the copied fields are what's tested
        run_prep(cfg, conn, role, Posting("checklist", [], "", role["url"]), FixedDrafts())
    saved = FORMS / "lever-waabi.rendered.html"  # third-party page: kept locally, not in the repo
    lever_questions = parse_lever_apply(saved.read_text()) if saved.exists() else []
    run_prep(cfg, conn, waabi, Posting("lever", lever_questions, "Waabi builds self-driving trucks.", waabi["url"]),
             FixedDrafts())
    conn.close()
    print(f"extension e2e environment ready in {E2E}")


if __name__ == "__main__":
    main()
