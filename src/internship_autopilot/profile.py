"""profile/profile.yaml and profile/answers.yaml (SPEC §11). Both are mine and gitignored; the app
only ever copies from them (eligibility answers) or tailors from them (short answers)."""
import copy
from pathlib import Path
from typing import Any

import yaml

from .config import Config

PROFILE_TEMPLATE: dict[str, Any] = {
    "contact": {"first_name": "", "last_name": "", "preferred_name": "", "email": "", "phone": "",
                "address": "", "city": "", "state": "", "postal_code": "", "country": "",
                "linkedin": "", "github": "", "portfolio": ""},
    "education": {"school": "", "degree": "", "major": "", "minor": "", "class_standing": "", "start_month": "",
                  "start_year": "", "graduation_month": "", "graduation_year": "", "gpa": "", "gpa_scale": "",
                  "coursework": [], "college": "",
                  "other": []},  # other schools for the resume, one per line: "School | detail | date"
    # Copied into forms exactly, never drafted. Use true/false for the yes/no ones.
    "eligibility": {"authorized_to_work_us": None, "needs_sponsorship_now": None, "needs_sponsorship_future": None,
                    "us_person_status": "",  # US Citizen | Lawful Permanent Resident | Protected Person | None
                    "age_18_or_over": None, "willing_to_relocate": None,
                    "onsite_ok": None, "available_terms": [], "available_from": "", "available_to": ""},
    # resume = the default; resumes = one per role category (prep picks the matching one)
    "documents": {"resume": "", "resumes": {"software": "", "ai_ml": "", "product": "", "quant": "", "hardware": ""},
                  "transcript": "", "cover_letter": ""},
    "current_company": "",
    # in_resumes: which resume variants list this entry (empty = all); prep picks bullets from the chosen one
    # section: the resume heading it goes under (blank = "Work Experience"; e.g. "Leadership")
    "experience": [],  # each: {company, title, location, start, end, section, bullets: [...], in_resumes: [...]}
    "projects": [],  # each: {name, role, dates, link, bullets: [...], in_resumes: [...]}
    "skills": {"languages": [], "frameworks": [], "tools": []},
    "preferences": {"role_ranking": [], "tech_interests": [], "top_languages": []},
    # Voluntary self-identification. Leave blank for "Decline to answer".
    "eeo": {"gender": "", "race_ethnicity": "", "hispanic_latino": "", "veteran": "", "disability": ""},
    "test_scores": {},
    # Per resume variant: section order and bullets left off (edited in the Profile tab's Resumes card)
    "resume_layouts": {},
}

ANSWERS_TEMPLATE: dict[str, Any] = {
    # Raw material, not answers to paste: the app rewrites these for each company and question.
    "why_company": "",  # what I care about in a company and why (for "why us" questions)
    "not_on_resume": "",  # something not on my resume
    "proudest_project": "",
    "what_makes_me_unique": "",
    "how_heard": "",  # how I usually find roles (e.g. "SimplifyJobs internship list")
    "other": {},  # any other saved answers: short key -> notes
}

# Fields most Greenhouse/Lever/Workday internship forms ask (SPEC §11): (path, label)
CHECKLIST: list[tuple[str, str]] = [
    ("contact.first_name", "First name"), ("contact.last_name", "Last name"), ("contact.email", "Email"),
    ("contact.phone", "Phone"), ("contact.city", "City"), ("contact.state", "State"), ("contact.country", "Country"),
    ("contact.linkedin", "LinkedIn"), ("contact.github", "GitHub"),
    ("education.school", "School"), ("education.degree", "Degree"), ("education.major", "Major"),
    ("education.graduation_month", "Graduation month"), ("education.graduation_year", "Graduation year"),
    ("education.gpa", "GPA"), ("education.gpa_scale", "GPA scale"),
    ("eligibility.authorized_to_work_us", "Authorized to work in the US"),
    ("eligibility.needs_sponsorship_now", "Needs sponsorship now"),
    ("eligibility.needs_sponsorship_future", "Needs sponsorship in the future"),
    ("eligibility.age_18_or_over", "18 or older"),
    ("eligibility.us_person_status", "U.S. person status (export-control questions)"), ("eligibility.willing_to_relocate", "Willing to relocate"),
    ("eligibility.onsite_ok", "OK working on-site"), ("eligibility.available_terms", "Available terms"),
    ("documents.resume", "Resume PDF (default)"), ("documents.transcript", "Unofficial transcript PDF"),
    ("experience", "Experience (same facts as the resume)"), ("projects", "Projects"),
]
ANSWER_CHECKLIST = [("why_company", "What I care about in a company"), ("not_on_resume", "Something not on my resume"),
                    ("proudest_project", "Proudest project"), ("what_makes_me_unique", "What makes me unique"),
                    ("how_heard", "How I hear about roles")]


def _path(cfg: Config, name: str) -> Path:
    return cfg.path("profile_dir") / name


def _merge(template: Any, data: Any) -> Any:
    if isinstance(template, dict) and isinstance(data, dict):
        out = {k: _merge(v, data.get(k)) for k, v in template.items()}
        out.update({k: v for k, v in data.items() if k not in template})
        return out
    return copy.deepcopy(template) if data is None else data


def _load(cfg: Config, name: str, template: dict[str, Any]) -> dict[str, Any]:
    p = _path(cfg, name)
    data = yaml.safe_load(p.read_text()) if p.exists() else {}
    return _merge(template, data or {})


def _save(cfg: Config, name: str, data: dict[str, Any]) -> None:
    p = _path(cfg, name)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100))


def load_profile(cfg: Config) -> dict[str, Any]:
    return _load(cfg, "profile.yaml", PROFILE_TEMPLATE)


def load_answers(cfg: Config) -> dict[str, Any]:
    return _load(cfg, "answers.yaml", ANSWERS_TEMPLATE)


def save_profile(cfg: Config, data: dict[str, Any]) -> None:
    _save(cfg, "profile.yaml", _merge(PROFILE_TEMPLATE, data))


def save_answers(cfg: Config, data: dict[str, Any]) -> None:
    _save(cfg, "answers.yaml", _merge(ANSWERS_TEMPLATE, data))


def get(data: dict[str, Any], path: str) -> Any:
    cur: Any = data
    for part in path.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def is_empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def missing(profile: dict[str, Any], answers: dict[str, Any]) -> list[dict[str, str]]:
    out = [{"path": p, "label": label, "file": "profile"} for p, label in CHECKLIST if is_empty(get(profile, p))]
    out += [{"path": p, "label": label, "file": "answers"} for p, label in ANSWER_CHECKLIST if is_empty(answers.get(p))]
    return out


RESUME_VARIANTS = {"software": "Software", "ai_ml": "Data / AI / ML", "product": "Product", "quant": "Quant",
                   "hardware": "Hardware"}
CATEGORY_RESUME = {"Software Engineering": "software", "Data Science, AI & Machine Learning": "ai_ml",
                   "Product Management": "product", "Quantitative Finance": "quant", "Hardware Engineering": "hardware"}


def resume_for(prof: dict[str, Any], category: str | None) -> tuple[str, str]:
    """(variant, path) of the resume to send for a role category; falls back to the default resume."""
    variant = CATEGORY_RESUME.get(category or "", "")
    path = (get(prof, "documents.resumes") or {}).get(variant) if variant else ""
    if path:
        return variant, path
    return "default", get(prof, "documents.resume") or ""


def resume_label(variant: str) -> str:
    return RESUME_VARIANTS.get(variant, "Default") + " resume"


def save_upload(cfg: Config, kind: str, content: bytes) -> str:
    variant = kind.removeprefix("resume_") if kind.startswith("resume_") else None
    if variant is not None and variant not in RESUME_VARIANTS:
        raise ValueError(f"Unknown resume variant {variant}")
    if variant is None and kind not in ("resume", "transcript", "cover_letter"):
        raise ValueError(f"Unknown document {kind}")
    if not content.startswith(b"%PDF"):
        raise ValueError("Please upload a PDF")
    if len(content) > 15_000_000:
        raise ValueError("PDF is larger than 15 MB")
    rel = f"resumes/{variant}.pdf" if variant else f"{kind}.pdf"
    p = _path(cfg, rel)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(content)
    prof = load_profile(cfg)
    if variant:
        prof["documents"]["resumes"][variant] = f"profile/{rel}"
    else:
        prof["documents"][kind] = f"profile/{rel}"
    save_profile(cfg, prof)
    return f"profile/{rel}"


def as_text(profile: dict[str, Any]) -> str:
    """The profile as plain text for drafting prompts (empty fields left out)."""
    def walk(v: Any, prefix: str = "") -> list[str]:
        if isinstance(v, dict):
            return [line for k, x in v.items() for line in walk(x, f"{prefix}{k}.")]
        if isinstance(v, list):
            if all(isinstance(x, dict) for x in v):
                return [line for i, x in enumerate(v) for line in walk(x, f"{prefix}{i + 1}.")]
            return [f"{prefix.rstrip('.')}: {', '.join(map(str, v))}"] if v else []
        return [] if is_empty(v) else [f"{prefix.rstrip('.')}: {v}"]
    return "\n".join(walk({k: v for k, v in profile.items() if k != "eeo"}))
