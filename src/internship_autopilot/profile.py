"""profile/profile.yaml and profile/answers.yaml (SPEC §11). Both are mine and gitignored; the app
only ever copies from them (eligibility answers) or tailors from them (short answers)."""
import copy
import re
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
    "documents": {"resume": "", "resumes": {"software": "", "ai_ml": "", "product": "", "security": "", "platform": "",
                                            "fintech": ""},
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


# One resume per kind of role I apply to. The chooser below picks one for each role from its title, its
# company and its list category; I can override it for any role.
RESUME_VARIANTS = {"software": "SWE", "ai_ml": "AI / ML", "product": "Product / TPM",
                   "security": "Security & Identity", "platform": "Platform Engineering", "fintech": "Fintech / Banks"}
# The title says what the job is, so it wins over the company; first match wins.
TITLE_RULES: list[tuple[str, str, str]] = [
    ("security", "security or identity work",
     r"secur|identity|\biam\b|appsec|cyber|infosec|threat|vulnerab|penetration|pentest|red team|"
     r"blue team|cryptograph|zero trust|authentication|access management|incident response|forensic"),
    ("product", "product or program management",
     r"product manag|product owner|product analyst|program manag|\btpm\b|\bapm\b|product management"),
    ("platform", "platform or infrastructure work",
     r"platform|infrastructure|\binfra\b|site reliability|\bsre\b|devops|dev ops|\bcloud\b|reliability|"
     r"production engineer|kubernetes|developer productivity|developer experience|release engineer|"
     r"distributed systems|\bnetwork(ing)? engineer"),
    ("ai_ml", "AI, ML or data work",
     r"machine learning|\bml\b|\bai\b|artificial intelligence|data scien|deep learning|\bllm|\bnlp\b|"
     r"computer vision|gen ?ai|generative|applied scien|research scien|data engineer|data analy|analytics"),
]
# Banks, trading firms, payments and other fintech: by name, or by words that only finance companies use.
FINTECH_WORDS = (r"\bbank|bancorp|banco\b|financial|\bfinance\b|securities|capital markets|asset management|"
                 r"investments?\b|\btrading\b|payments?\b|credit union|\bwealth\b|brokerage|\bfintech|\bcredit\b|"
                 r"\bfund\b|\bquant")
FINTECH_COMPANIES = {
    "jpmorgan", "jp morgan", "jpmorganchase", "goldman sachs", "morgan stanley", "citi", "citigroup", "citadel",
    "wells fargo", "capital one", "american express", "amex", "visa", "mastercard", "stripe", "plaid", "robinhood",
    "coinbase", "chime", "sofi", "brex", "ramp", "paypal", "block", "square", "affirm", "klarna", "marqeta",
    "fidelity", "vanguard", "charles schwab", "schwab", "blackrock", "two sigma", "jane street", "d. e. shaw",
    "de shaw", "hudson river trading", "jump trading", "point72", "millennium", "bridgewater", "susquehanna",
    "sig", "imc", "optiver", "drw", "akuna", "virtu", "tower research", "bloomberg", "nasdaq", "cme group",
    "intercontinental exchange", "ice", "state street", "bny", "bny mellon", "northern trust", "pnc", "truist",
    "us bank", "u.s. bank", "td", "hsbc", "barclays", "deutsche bank", "ubs", "rbc", "bmo", "discover",
    "synchrony", "ally", "fannie mae", "freddie mac", "moody's", "s&p global", "msci", "fiserv", "fis",
    "global payments", "intuit", "nubank", "mercury", "wise", "revolut", "carta", "addepar", "bill.com",
    "toast", "adyen", "ripple", "kraken", "gemini", "circle", "chicago trading company", "five rings",
    "old mission", "peak6", "wolverine trading", "geneva trading", "belvedere trading", "flow traders",
    "man group", "aqr", "renaissance technologies", "voleon", "cubist", "balyasny", "schonfeld", "verition",
    "lazard", "evercore", "jefferies", "raymond james", "edward jones", "lpl financial", "t. rowe price",
    "invesco", "franklin templeton", "nuveen", "tiaa", "wealthfront", "betterment", "jpmorgan chase", "icapital", "icapital network", "addepar",
}
# AI companies: "AI" in the name (Overland AI, Scale AI, C3.ai) or a known AI lab. A general engineering role
# there is AI work, so it gets the AI / ML resume.
AI_COMPANY_WORDS = r"\bai\b|\.ai\b|artificial intelligence|machine learning|\bautonomy\b|\bautonomous\b"
AI_COMPANIES = {
    "openai", "anthropic", "deepmind", "google deepmind", "cohere", "hugging face", "huggingface", "perplexity",
    "mistral", "character.ai", "runway", "midjourney", "stability ai", "databricks", "scale", "scale ai",
    "anyscale", "together ai", "glean", "harvey", "cognition", "sierra", "adept", "inflection", "xai", "x.ai",
    "nuro", "aurora", "waymo", "zoox", "applied intuition", "skild ai", "physical intelligence", "figure",
    "abridge", "hebbia", "writer", "jasper", "weights & biases", "pinecone", "labelbox", "snorkel ai",
}
CATEGORY_RESUME = {"Software Engineering": "software", "Data Science, AI & Machine Learning": "ai_ml",
                   "Product Management": "product", "Quantitative Finance": "fintech"}


def is_fintech(company: str) -> bool:
    c = re.sub(r"\s+", " ", (company or "").lower()).strip()
    base = re.sub(r"[,.]?\s+(inc|llc|ltd|corp|corporation|co|group|holdings|& co)\.?$", "", c)
    if c in FINTECH_COMPANIES or base in FINTECH_COMPANIES or re.search(FINTECH_WORDS, c):
        return True
    # Longer names also match inside a fuller one ("JPMorgan Chase & Co."); short ones (ICE, TD) only exactly.
    return any(len(n) >= 5 and re.search(rf"(^|\W){re.escape(n)}(\W|$)", c) for n in FINTECH_COMPANIES)


def is_ai_company(company: str) -> bool:
    c = re.sub(r"\s+", " ", (company or "").lower()).strip()
    c = re.sub(r",? (inc|llc|corp|corporation|co|ltd)\.?$", "", c)
    return c in AI_COMPANIES or bool(re.search(AI_COMPANY_WORDS, c))


def resume_candidates(role: dict[str, Any] | str | None) -> list[tuple[str, str]]:
    """The resume types a role calls for, best first, each with the reason: (variant, why)."""
    if isinstance(role, str) or role is None:  # just a list category
        role = {"category": role}
    out: list[tuple[str, str]] = []
    if (chosen := role.get("resume_variant")) in RESUME_VARIANTS:
        out.append((chosen, "you chose it for this role"))
    title = (role.get("title") or "").lower()
    for variant, why, pattern in TITLE_RULES:
        if re.search(pattern, title):
            out.append((variant, f"the title mentions {why}"))
    if is_fintech(role.get("company") or ""):
        out.append(("fintech", f"{role.get('company')} is a bank or fintech company"))
    if is_ai_company(role.get("company") or ""):
        out.append(("ai_ml", f"{role.get('company')} is an AI company"))
    if v := CATEGORY_RESUME.get(role.get("category") or ""):
        out.append((v, f"it's listed under {role.get('category')}"))
    out.append(("software", "it's the general resume for engineering roles"))
    seen: dict[str, str] = {}
    for v, why in out:
        seen.setdefault(v, why)  # keep each type once, with its first (strongest) reason
    return list(seen.items())


def resume_choice(prof: dict[str, Any], role: dict[str, Any] | str | None) -> dict[str, str]:
    """The resume to send: the best type I have a file for, else my default resume."""
    files = get(prof, "documents.resumes") or {}
    wanted = resume_candidates(role)
    for variant, why in wanted:
        if files.get(variant):
            note = "" if variant == wanted[0][0] else f" (no {RESUME_VARIANTS[wanted[0][0]]} resume uploaded)"
            return {"variant": variant, "path": files[variant], "reason": why + note, "wanted": wanted[0][0]}
    return {"variant": "default", "path": get(prof, "documents.resume") or "", "wanted": wanted[0][0],
            "reason": f"no {RESUME_VARIANTS[wanted[0][0]]} resume uploaded, so the default"}


def resume_for(prof: dict[str, Any], role: dict[str, Any] | str | None) -> tuple[str, str]:
    """(variant, path) of the resume to send for a role (or a bare list category)."""
    c = resume_choice(prof, role)
    return c["variant"], c["path"]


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
