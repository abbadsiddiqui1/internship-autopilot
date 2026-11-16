"""Resume variants (SPEC §12 Phase 7): one resume per role type, built from profile/profile.yaml.

Each variant picks which experience, projects and bullets it shows (entries by `in_resumes`, bullets by
the variant's `hide` list) and the order of its sections. Text is copied from the profile exactly: nothing
is reworded or invented. The PDF is printed from `templates/resume.html` by headless Chrome into
profile/resumes/generated/ (gitignored with the rest of profile/). A generated PDF is only sent with
applications once I press "Use" for that variant; an uploaded resume stays in use until then."""
import hashlib
import html
import json
import re
import shutil
import subprocess
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from string import Template
from typing import Any

from . import profile as profile_mod
from .config import Config
from .prep import US_STATES

SECTIONS = {"education": "Education", "skills": "Technical Skills", "projects": "Projects", "experience": "Experience"}
DEFAULT_ORDER = ["education", "skills", "projects", "experience"]
SKILL_LABELS = {"languages": "Languages", "frameworks": "Frameworks/Libraries", "databases": "Databases",
                "tools": "Tools/Platforms"}
TEMPLATE = Path(__file__).parent / "templates" / "resume.html"
CHROME_PATHS = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                "/Applications/Chromium.app/Contents/MacOS/Chromium", "google-chrome", "chromium"]
STATE_ABBR = {name: abbr for abbr, name in US_STATES.items()}
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]


USED_FOR = {
    "software": "general software engineering roles",
    "ai_ml": "AI, ML and data roles",
    "product": "product and technical program management roles",
    "security": "security and identity roles",
    "platform": "platform, infrastructure, cloud and SRE roles",
    "fintech": "roles at banks, trading firms and fintech companies",
    "default": "anything with no better match",
}


class ResumeError(RuntimeError):
    pass


def variants() -> dict[str, str]:
    return {**profile_mod.RESUME_VARIANTS, "default": "Default"}


def _check(variant: str) -> None:
    if variant not in variants():
        raise ResumeError(f"Unknown resume variant {variant}")


def layout(prof: dict[str, Any], variant: str) -> dict[str, Any]:
    saved = (prof.get("resume_layouts") or {}).get(variant) or {}
    order = [s for s in saved.get("order") or [] if s in SECTIONS]
    order += [s for s in DEFAULT_ORDER if s not in order]
    return {"order": order, "hide": [h for h in saved.get("hide") or [] if isinstance(h, str)]}


def _shown(entry: dict[str, Any], variant: str) -> bool:
    on = entry.get("in_resumes") or []
    return variant == "default" or not on or variant in on


def entries(prof: dict[str, Any], section: str, variant: str) -> list[dict[str, Any]]:
    """The section's entries on this variant, each with only the bullets it shows."""
    hide = set(layout(prof, variant)["hide"])
    out = []
    for e in prof.get(section) or []:
        if not isinstance(e, dict) or not _shown(e, variant):
            continue
        bullets = [b.strip() for b in e.get("bullets") or [] if isinstance(b, str) and b.strip() and b.strip() not in hide]
        out.append({**e, "bullets": bullets})
    return out


def _e(s: Any) -> str:
    return html.escape(str(s or "").strip())


def _link(url: str, text: str) -> str:
    url = url.strip()
    if not url:
        return text
    href = url if re.match(r"https?://", url) else f"https://{url}"
    return f'<a href="{_e(href)}">{text}</a>'


def _when(month: str, year: str) -> str:
    m = str(month or "").strip()
    if m.isdigit() and 1 <= int(m) <= 12:
        m = MONTHS[int(m) - 1]
    return " ".join(x for x in (m, str(year or "").strip()) if x)


def _dates(e: dict[str, Any]) -> str:
    if e.get("dates"):
        return str(e["dates"])
    return " - ".join(x for x in (str(e.get("start") or "").strip(), str(e.get("end") or "").strip()) if x)


def _bullets(bs: list[str]) -> str:
    return "<ul>" + "".join(f"<li>{_e(b)}</li>" for b in bs) + "</ul>" if bs else ""


def _section(title: str, body: str) -> str:
    return f'<section><h2>{_e(title)}</h2>{body}</section>' if body else ""


def render_html(prof: dict[str, Any], variant: str) -> str:
    _check(variant)
    c, ed = prof.get("contact") or {}, prof.get("education") or {}
    name = " ".join(x for x in (c.get("first_name"), c.get("last_name")) if x) or "Your name"
    state = str(c.get("state") or "").strip()
    place = ", ".join(x for x in (c.get("city"), STATE_ABBR.get(state, state)) if x)
    strip = lambda u: re.sub(r"^https?://(www\.)?", "", str(u)).rstrip("/")  # noqa: E731
    contact = [_e(place)] if place else []
    if c.get("email"):
        contact.append(f'<a href="mailto:{_e(c["email"])}">{_e(c["email"])}</a>')
    if c.get("phone"):
        contact.append(_e(c["phone"]))
    for k in ("linkedin", "github", "portfolio"):
        if c.get(k):
            contact.append(_link(str(c[k]), _e(strip(c[k]))))

    parts: dict[str, str] = {}
    school = "".join(filter(None, [f"<strong>{_e(ed.get('school'))}</strong>" if ed.get("school") else "",
                                   f" | {_e(ed.get('college'))}" if ed.get("college") else ""]))
    degree = ", ".join(_e(x) for x in (ed.get("degree"), ed.get("major")) if x)
    if ed.get("minor"):
        degree += f", Minor in {_e(ed['minor'])}"
    grad = _when(ed.get("graduation_month"), ed.get("graduation_year"))
    edu = ""
    if school:
        edu += f'<div class="row"><span>{school}</span></div>'
    if degree or grad:
        edu += f'<div class="row"><span>{degree}</span><em>{"Expected " + _e(grad) if grad else ""}</em></div>'
    if ed.get("gpa"):
        edu += f'<div class="row"><span>GPA: {_e(ed["gpa"])}{" / " + _e(ed["gpa_scale"]) if ed.get("gpa_scale") else ""}</span></div>'
    if ed.get("coursework"):
        edu += f'<div class="row"><span>Relevant coursework: {", ".join(_e(x) for x in ed["coursework"])}</span></div>'
    for line in ed.get("other") or []:  # "School | detail | date", e.g. a high school
        bits = [b.strip() for b in str(line).split("|")]
        if bits and bits[0]:
            date = bits.pop() if len(bits) >= 3 else ""
            edu += (f'<div class="row"><span><strong>{_e(bits[0])}</strong>'
                    f'{"".join(" | " + _e(b) for b in bits[1:] if b)}</span><em>{_e(date)}</em></div>')
    parts["education"] = _section(SECTIONS["education"], edu)

    raw = prof.get("skills") or {}
    skills = {**{k: raw[k] for k in SKILL_LABELS if k in raw}, **raw}  # the usual resume order first
    rows = "".join(f'<div><strong>{_e(SKILL_LABELS.get(k, k.replace("_", " ").title()))}</strong>: '
                   f'{", ".join(_e(x) for x in v)}</div>' for k, v in skills.items() if isinstance(v, list) and v)
    parts["skills"] = _section(SECTIONS["skills"], rows)

    proj = ""
    for p in entries(prof, "projects", variant):
        tech = f' <em>({_e(p["tech"])})</em>' if p.get("tech") else ""
        role = f", {_e(p['role'])}" if p.get("role") else ""
        title = _link(str(p.get("link") or ""), f"<strong>{_e(p.get('name'))}</strong>")
        proj += (f'<div class="entry"><div class="row"><span>{title}{role}{tech}</span>'
                 f'<em>{_e(_dates(p))}</em></div>{_bullets(p["bullets"])}</div>')
    parts["projects"] = _section(SECTIONS["projects"], proj)

    # Experience is split by each entry's `section` (e.g. "Leadership"), in the order they first appear.
    groups: dict[str, str] = {}
    for x in entries(prof, "experience", variant):
        head = ", ".join(_e(v) for v in (x.get("company"), x.get("title")) if v)
        loc = f' | {_e(x["location"])}' if x.get("location") else ""
        sec = str(x.get("section") or "").strip() or "Work Experience"
        groups[sec] = groups.get(sec, "") + (
            f'<div class="entry"><div class="row"><span><strong>{head}</strong>{loc}</span>'
            f'<em>{_e(_dates(x))}</em></div>{_bullets(x["bullets"])}</div>')
    parts["experience"] = "".join(_section(t, b) for t, b in groups.items())

    body = "".join(parts[s] for s in layout(prof, variant)["order"])
    return Template(TEMPLATE.read_text()).substitute(name=_e(name), contact=" | ".join(contact), body=body,
                                                     title=_e(f"{name} resume"))


# --- PDF ---------------------------------------------------------------------------------------------

def out_path(cfg: Config, variant: str) -> Path:
    return cfg.path("profile_dir") / "resumes" / "generated" / f"{variant}.pdf"


def rel(cfg: Config, p: Path) -> str:
    """Stored the way the profile stores documents: profile/<path inside the profile folder>."""
    return "profile/" + str(p.relative_to(cfg.path("profile_dir")))


def chrome(cfg: Config) -> str:
    for c in [(cfg.raw.get("resume") or {}).get("chrome"), *CHROME_PATHS]:
        if c and (Path(c).exists() or shutil.which(c)):
            return str(c)
    raise ResumeError("Building a resume PDF needs Google Chrome (or set resume.chrome in config.yaml)")


def page_count(pdf: bytes) -> int:
    return len(re.findall(rb"/Type\s*/Page(?![a-zA-Z])", pdf))


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def build(cfg: Config, variant: str, prof: dict[str, Any] | None = None) -> dict[str, Any]:
    prof = prof if prof is not None else profile_mod.load_profile(cfg)
    page = render_html(prof, variant)
    out = out_path(cfg, variant)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        src, pdf = Path(tmp) / "resume.html", Path(tmp) / "resume.pdf"
        src.write_text(page)
        try:
            r = subprocess.run([chrome(cfg), "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                                "--no-first-run", f"--user-data-dir={tmp}/chrome", f"--print-to-pdf={pdf}",
                                src.as_uri()], capture_output=True, text=True, timeout=60)
        except subprocess.TimeoutExpired as e:
            raise ResumeError("Chrome took over a minute to print the resume") from e
        if not pdf.exists() or not pdf.read_bytes().startswith(b"%PDF"):
            raise ResumeError(f"Chrome didn't print the resume: {(r.stderr or '').strip()[-300:]}")
        data = pdf.read_bytes()
    out.write_bytes(data)
    meta = {"variant": variant, "path": rel(cfg, out), "pages": page_count(data),
            "built_at": datetime.now(UTC).isoformat(timespec="seconds"), "digest": _digest(page)}
    out.with_suffix(".json").write_text(json.dumps(meta, indent=2))
    return meta


def generated(cfg: Config, variant: str, prof: dict[str, Any]) -> dict[str, Any] | None:
    meta_file = out_path(cfg, variant).with_suffix(".json")
    if not meta_file.exists() or not out_path(cfg, variant).exists():
        return None
    meta = json.loads(meta_file.read_text())
    return {**meta, "stale": meta.get("digest") != _digest(render_html(prof, variant))}


def in_use(prof: dict[str, Any], variant: str) -> str:
    docs = prof.get("documents") or {}
    return str(docs.get("resume") if variant == "default" else (docs.get("resumes") or {}).get(variant) or "")


def use(cfg: Config, variant: str) -> dict[str, Any]:
    """Send this variant's generated PDF with applications from now on (builds it if it's missing or old)."""
    _check(variant)
    prof = profile_mod.load_profile(cfg)
    g = generated(cfg, variant, prof)
    if not g or g["stale"]:
        g = build(cfg, variant, prof)
    if variant == "default":
        prof["documents"]["resume"] = g["path"]
    else:
        prof["documents"]["resumes"][variant] = g["path"]
    profile_mod.save_profile(cfg, prof)
    return g


def rebuild_in_use(cfg: Config) -> list[str]:
    """After a profile edit: rebuild the generated resumes that are in use and out of date, so what gets
    uploaded always matches the profile. Returns the variants rebuilt."""
    prof = profile_mod.load_profile(cfg)
    done = []
    for v in variants():
        g = generated(cfg, v, prof)
        if g and g["stale"] and in_use(prof, v) == g["path"]:
            build(cfg, v, prof)
            done.append(v)
    return done


def overview(cfg: Config, prof: dict[str, Any], open_counts: dict[str, int]) -> list[dict[str, Any]]:
    out = []
    for v, name in variants().items():
        g = generated(cfg, v, prof)
        using = in_use(prof, v)
        out.append({
            "variant": v, "label": name, "used_for": USED_FOR.get(v, ""),
            "open_roles": open_counts.get(v, 0) if v != "default" else None,
            "in_use": using, "using_generated": bool(g and using == g["path"]), "generated": g,
            "layout": layout(prof, v),
            "sections": {s: [{"title": e.get("name") or ", ".join(x for x in (e.get("company"), e.get("title")) if x),
                              "index": i, "shown": _shown(e, v),
                              "bullets": [{"text": b.strip(), "shown": b.strip() not in layout(prof, v)["hide"]}
                                          for b in e.get("bullets") or [] if isinstance(b, str) and b.strip()]}
                             for i, e in enumerate(prof.get(s) or []) if isinstance(e, dict)]
                         for s in ("projects", "experience")},
        })
    return out


def set_layout(cfg: Config, variant: str, body: dict[str, Any]) -> dict[str, Any]:
    """Save a variant's choices: section order, hidden bullets, and which entries it shows."""
    _check(variant)
    prof = profile_mod.load_profile(cfg)
    lay = layout(prof, variant)
    if "order" in body:
        if sorted(body["order"]) != sorted(SECTIONS):
            raise ResumeError(f"order must list each of {', '.join(SECTIONS)} once")
        lay["order"] = list(body["order"])
    if "hide" in body:
        lay["hide"] = [str(h).strip() for h in body["hide"] if str(h).strip()]
    prof.setdefault("resume_layouts", {})[variant] = lay
    # Entry visibility lives on the entry (in_resumes; empty = on every resume), shared with prep.
    for section, shown in (body.get("entries") or {}).items():
        if section not in ("projects", "experience") or variant == "default":
            continue
        for i, e in enumerate(prof.get(section) or []):
            if str(i) not in shown and i not in shown:
                continue
            on = list(e.get("in_resumes") or [])
            want = bool(shown.get(str(i), shown.get(i)))
            if want == _shown(e, variant):
                continue
            if want:
                on.append(variant)
            else:
                # An empty list means "every resume", so an entry left on none keeps only the default.
                on = [v for v in (on or list(profile_mod.RESUME_VARIANTS)) if v != variant] or ["default"]
            e["in_resumes"] = on
    profile_mod.save_profile(cfg, prof)
    return prof
