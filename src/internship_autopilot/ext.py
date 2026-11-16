"""The Autopilot Fill extension's side of the app (SPEC §15.3). The extension reads the fields on an
application page and asks here what to put in each; every value comes from the same profile rules as
prep (copied, never drafted, for eligibility) or from the role's reviewed prep drafts. Nothing here
submits anything: /submitted only records what I sent after the confirmation page appears."""
import re
import sqlite3
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import applications, prep, profile, roles
from .config import Config
from .db import connect, now_iso, transaction

RECENT_OPEN_MINUTES = 30
GENERIC_WORDS = {"university", "college", "of", "the", "at", "and", "state", "institute", "school", "technology",
                 "community", "in", "for", "science", "sciences", "arts"}
US_STATES = prep.US_STATES
UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"


# --- which role is this page? ---------------------------------------------------------------------------

def ats_ids(url: str) -> set[tuple[str, str]]:
    """Job IDs an application URL carries, so the posting page, its /apply page and an embedded form all
    match the same role."""
    p = urlparse(url)
    host, path, qs = (p.hostname or "").lower(), p.path, parse_qs(p.query)
    out: set[tuple[str, str]] = set()
    if "greenhouse.io" in host:
        if m := re.search(r"/jobs/(\d+)", path):
            out.add(("greenhouse", m.group(1)))
        if "token" in qs:
            out.add(("greenhouse", qs["token"][0]))
    if "gh_jid" in qs:
        out.add(("greenhouse", qs["gh_jid"][0]))
    if "lever.co" in host and (m := re.search(UUID, path)):
        out.add(("lever", m.group(0)))
    if "ashbyhq.com" in host and (m := re.search(UUID, path)):
        out.add(("ashby", m.group(0)))
    if "smartrecruiters.com" in host and (m := re.search(r"/(\d{10,})", path)):
        out.add(("smartrecruiters", m.group(1)))
    if "workable.com" in host and (m := re.search(r"/j/([0-9A-F]{6,})", path, re.I)):
        out.add(("workable", m.group(1).upper()))
    if "applytojob.com" in host and (m := re.search(r"/apply/([A-Za-z0-9]{6,})", path)):
        out.add(("jazzhr", m.group(1)))
    if "myworkday" in host:
        # .../job/<place>/<title>_R-103629[/apply/applyManually]: the requisition ID ends the job segment.
        for seg in path.split("/"):
            if m := re.search(r"_((?:JR|R|REQ)?[-\d]{4,}[\w-]*)$", seg):
                out.add(("workday", m.group(1).lower()))
    return out


def normalize_url(url: str) -> str:
    p = urlparse(url)
    host = (p.hostname or "").lower().removeprefix("www.")
    path = re.sub(r"/(apply|application)/?$", "", p.path.rstrip("/"))
    return f"{host}{path}"


def match_role(conn: sqlite3.Connection, url: str, now: datetime | None = None) -> dict[str, Any]:
    """{role, how, candidates}: how is 'id' (job ID in the URL), 'url', 'recent' (opened from the app in the
    last 30 minutes; a guess I can change in the side panel) or None."""
    now = now or datetime.now(UTC)
    ids, norm = ats_ids(url), normalize_url(url)
    rows = roles.all_roles(conn)
    by_id = [r for r in rows if ids and ats_ids(r["url"]) & ids]
    by_url = [r for r in rows if normalize_url(r["url"]) == norm]
    since = (now - timedelta(minutes=RECENT_OPEN_MINUTES)).isoformat()
    recent = sorted((r for r in rows if r.get("opened_at") and r["opened_at"] >= since),
                    key=lambda r: r["opened_at"], reverse=True)
    for how, found in (("id", by_id), ("url", by_url)):
        if found:
            found.sort(key=lambda r: r.get("opened_at") or "", reverse=True)  # the one I just opened first,
            found.sort(key=lambda r: not r["is_open"])  # then open roles before closed ones (stable sorts)
            return {"role": brief(found[0]), "how": how, "candidates": [brief(r) for r in found[:5]]}
    if recent:
        return {"role": brief(recent[0]), "how": "recent", "candidates": [brief(r) for r in recent[:5]]}
    return {"role": None, "how": None, "candidates": []}


def brief(r: dict[str, Any]) -> dict[str, Any]:
    return {k: r.get(k) for k in ("id", "company", "title", "url", "system", "tier", "category", "is_open",
                                  "application_id", "application_status")}


# --- background prep (one at a time per role) ------------------------------------------------------------

class PrepJobs:
    """Runs prep in a background thread so the extension can fill the copied fields at once and the
    drafts when they're ready."""

    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.lock = threading.Lock()
        self.running: set[str] = set()
        self.errors: dict[str, str] = {}

    def state(self, conn: sqlite3.Connection, role_id: str) -> str:
        with self.lock:
            if role_id in self.running:
                return "running"
            if role_id in self.errors:
                return "error"
        return "ready" if prep.load_prep(conn, role_id) else "none"

    def start(self, role: dict[str, Any]) -> bool:
        with self.lock:
            if role["id"] in self.running:
                return False
            self.running.add(role["id"])
            self.errors.pop(role["id"], None)
        threading.Thread(target=self._run, args=(role,), daemon=True).start()
        return True

    def _run(self, role: dict[str, Any]) -> None:
        import asyncio

        from . import llm

        conn = connect(self.cfg.path("database"))
        try:
            model = llm.ClaudePrep(self.cfg) if llm.available(self.cfg) else None
            asyncio.run(prep.prepare(self.cfg, conn, role, model))
        except Exception as e:  # noqa: BLE001 - shown in the side panel
            with self.lock:
                self.errors[role["id"]] = f"{type(e).__name__}: {e}"
        finally:
            conn.close()
            with self.lock:
                self.running.discard(role["id"])


# --- what goes in each field ------------------------------------------------------------------------------

@dataclass
class Field:
    key: str
    label: str
    type: str  # text | textarea | select | multi_select | radio | checkbox | file | search
    required: bool = False
    options: list[str] | None = None

    @classmethod
    def parse(cls, d: dict[str, Any]) -> "Field":
        return cls(key=str(d.get("key") or ""), label=clean_label(str(d.get("label") or "")),
                   type=str(d.get("type") or "text"), required=bool(d.get("required")),
                   options=[str(o) for o in d.get("options") or []])


def clean_label(label: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\s*[*✱]\s*$", "", label.strip())).strip()


# Field keys that name a profile fact outright (Greenhouse and Lever's own field names).
KEY_RULES: list[tuple[str, str]] = [
    (r"^first_name$", "contact.first_name"), (r"^last_name$", "contact.last_name"),
    (r"^preferred_name$", "contact.preferred_name"), (r"^email$", "contact.email"), (r"^phone$", "contact.phone"),
    (r"^country$", "contact.country"), (r"^(candidate-)?location$", "location"), (r"^name$", "full_name"),
    (r"^org$", "current_company"), (r"^school--\d+$", "education.school"), (r"^degree--\d+$", "education.degree"),
    (r"^discipline--\d+$", "education.major"), (r"^start-month--\d+$", "education.start_month"),
    (r"^start-year--\d+$", "education.start_year"), (r"^end-month--\d+$", "education.graduation_month"),
    (r"^end-year--\d+$", "education.graduation_year"), (r"^resume$", "documents.resume"),
    (r"^cover_letter$", "documents.cover_letter"), (r"^transcript$", "documents.transcript"),
    # Ashby system fields
    (r"^_systemfield_name$", "full_name"), (r"^_systemfield_email$", "contact.email"),
    (r"^_systemfield_resume$", "documents.resume"), (r"^_systemfield_location$", "location"),
    # Workable / JazzHR and other plain forms
    (r"^(firstname|first-name|resumator-firstname-value)$", "contact.first_name"),
    (r"^(lastname|last-name|resumator-lastname-value)$", "contact.last_name"),
    (r"^(city|resumator-city-value)$", "contact.city"), (r"^(state|resumator-state-value)$", "contact.state"),
    (r"^(address|resumator-address-value|street)$", "contact.address"),
    (r"^(postcode|postal|zip|zipcode|resumator-postal-value)$", "contact.postal_code"),
]
FILE_KINDS = {"documents.resume": "resume", "documents.cover_letter": "cover_letter",
              "documents.transcript": "transcript"}
QTYPE = {"textarea": "textarea", "select": "select", "radio": "select", "multi_select": "multi_select",
         "checkbox": "multi_select", "file": "file"}


def field_key(f: Field) -> str | None:
    for pattern, key in KEY_RULES:
        if re.search(pattern, f.key):
            return key
    return prep.standard_key(question_of(f))


def question_of(f: Field) -> prep.Question:
    return prep.Question(id=f.key, label=f.label, required=f.required, type=QTYPE.get(f.type, "text"),
                         options=list(f.options or []), section="application")


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def prep_answer(p: dict[str, Any] | None, f: Field) -> dict[str, Any] | None:
    if not p:
        return None
    answers = p.get("answers") or []
    return (next((a for a in answers if a.get("id") == f.key), None)
            or next((a for a in answers if _norm(a.get("label", "")) == _norm(f.label)), None))


def search_terms(key: str, value: str, prof: dict[str, Any]) -> tuple[list[str], str]:
    """For type-to-search dropdowns (Greenhouse school, degree, location): what to type, and the text the
    chosen option must match."""
    g = profile.get
    if key == "location":
        city, state = g(prof, "contact.city") or "", g(prof, "contact.state") or ""
        state = US_STATES.get(state.strip().upper(), state)  # the lists spell states out: "Austin, Texas, …"
        return [city], ", ".join(x for x in (city, state) if x)
    if key == "education.degree":
        family = prep.degree_family(value)
        return ([family] if family else []) + [value], family or value
    # These lists search for the typed text inside names ("Austin" finds "University of Texas - Austin",
    # "Texas at Austin" finds nothing), so try the full name, then its most distinctive words.
    words = sorted({w for w in re.findall(r"[A-Za-z][A-Za-z.'&]+", value) if w.lower() not in GENERIC_WORDS},
                   key=lambda w: (-len(w), w))
    terms = [value, re.split(r"\s*[,–]\s*|\s+-\s+", value)[0], *words[:3]]
    return list(dict.fromkeys(t for t in terms if t)), value


def plan(cfg: Config, conn: sqlite3.Connection, role: dict[str, Any] | None, raw_fields: list[dict[str, Any]],
         jobs: PrepJobs | None = None) -> dict[str, Any]:
    prof, answers = profile.load_profile(cfg), profile.load_answers(cfg)
    p = prep.load_prep(conn, role["id"]) if role else None
    state = jobs.state(conn, role["id"]) if role and jobs else ("ready" if p else "none")
    if role and jobs and state == "none":
        jobs.start(role)
        state = "running"
    out = [fill_for(Field.parse(d), prof, answers, role, p, state, cfg) for d in raw_fields]
    choice = profile.resume_choice(prof, role)
    return {
        "role": brief(role) if role else None,
        "prep_state": state,
        "prep_error": jobs.errors.get(role["id"]) if role and jobs else None,
        "resume": {"variant": choice["variant"], "label": profile.resume_label(choice["variant"]), "path": choice["path"],
                   "reason": choice["reason"]},
        "fields": out,
        "drafts": [a for a in (p or {}).get("answers", []) if a.get("kind") in ("known", "new")],
        "missing": (p or {}).get("missing", []),
    }


def fill_for(f: Field, prof: dict[str, Any], answers: dict[str, Any], role: dict[str, Any] | str | None,
             p: dict[str, Any] | None, prep_state: str, cfg: Config) -> dict[str, Any]:
    base = {"key": f.key, "label": f.label, "type": f.type, "required": f.required}

    def result(status: str, action: str = "none", **kw: Any) -> dict[str, Any]:
        return {**base, "status": status, "action": action, **kw}

    def blank(reason: str, source: str | None = None, eligibility: bool = False) -> dict[str, Any]:
        # Optional fields I have nothing for are left empty quietly; required ones are mine to fill.
        if f.required or eligibility:
            return result("needs_input", note=reason, source=source)
        return result("skip", note=reason, source=source)

    key = field_key(f)
    q = question_of(f)
    eligibility = bool(key) and (key in prep.ELIGIBILITY or key.startswith("eligibility."))

    if f.type == "file":
        kind = FILE_KINDS.get(key or "") or ("resume" if re.search(r"(?i)resume|\bcv\b", f.label) else None)
        if kind == "resume":
            variant, path = profile.resume_for(prof, role)
            if path and document_path(cfg, path):
                return result("fill", "file", file=kind, value=profile.resume_label(variant), source=path)
            return blank("Upload a resume in the Profile tab", "documents.resume")
        if kind:
            stored = profile.get(prof, f"documents.{kind}")
            if stored and document_path(cfg, stored):
                return result("fill", "file", file=kind, value=stored, source=f"documents.{kind}")
            return blank(f"No {kind.replace('_', ' ')} in your profile", f"documents.{kind}")
        return blank(f"Upload for “{f.label}”")

    if key and key.startswith("documents."):
        return blank(f"“{f.label}” wants a link, not a file", key)  # e.g. Lever's "Transcript URL"

    if key:
        if key.endswith(("_month",)):
            month = prep.month_name(profile.get(prof, key))
            a = {"value": month, "source": key, "missing": None} if month else prep.standard_answer(key, q, prof, answers, role)
            if month and f.options:
                picked = prep._pick(month, f.options)
                a = {"value": picked, "source": key, "missing": None} if picked else \
                    {"value": prep.NEEDS.format(month), "source": key, "missing": key}
        elif key == "education.degree" and f.options:
            picked = prep.pick_degree(profile.get(prof, key) or "", f.options)
            a = {"value": picked, "source": key, "missing": None} if picked else prep.standard_answer(key, q, prof, answers, role)
        elif key == "contact.preferred_name" and f.required and not profile.get(prof, key):
            a = prep.standard_answer("contact.first_name", q, prof, answers, role)  # required: my first name
        else:
            a = prep.standard_answer(key, q, prof, answers, role)
        value = a["value"]
        if value.startswith("[NEEDS YOUR INPUT"):
            return blank(value[len("[NEEDS YOUR INPUT: "):-1], a["source"], eligibility)
        if f.type == "search":
            terms, match = search_terms(key, value, prof)
            return result("review", "search", value=value, search=terms, match=match, source=a["source"],
                          eligibility=eligibility, note="Picked from the site's list: check it's right")
        if f.type in ("select", "radio", "multi_select", "checkbox"):
            values = [value] if f.type in ("select", "radio") or key.startswith("eeo.") else \
                [o for o in f.options or [] if o in value.split(", ")] or [value]
            return result("fill", "select", value=values[0], values=values, source=a["source"], eligibility=eligibility)
        return result("fill", "text", value=value, source=a["source"], eligibility=eligibility)

    if f.type in ("select", "radio", "multi_select", "checkbox"):
        pa = prep_answer(p, f)
        if pa and pa.get("value") and not str(pa["value"]).startswith("[NEEDS") and pa["value"] in (f.options or []):
            return result("fill", "select", value=pa["value"], values=[pa["value"]], source=pa.get("source"))
        prefs = (profile.get(prof, "preferences.tech_interests") or []) + (profile.get(prof, "preferences.role_ranking") or [])
        picks = [o for o in f.options or [] if any(_norm(o) == _norm(x) for x in prefs)]
        if picks:
            return result("fill", "select", value=picks[0], values=picks if f.type in ("multi_select", "checkbox") else picks[:1],
                          source="preferences")
        if len(f.options or []) == 1 and f.required:
            return result("review", "select", value=f.options[0], values=f.options, source="only option")
        return blank(f"Choose for “{f.label}”")

    # Free text: the role's reviewed prep draft.
    pa = prep_answer(p, f)
    if pa and pa.get("draft"):
        draft = pa["draft"]
        if prep.NEEDS_RE.search(draft):
            return result("needs_input", draft=draft, note="The draft needs a fact from you first", source="draft")
        if not f.required and pa.get("kind") == "new":
            return result("skip", draft=draft, note="Optional question: draft in the side panel", source="draft")
        return result("review", "text", value=draft, source="draft", answer_key=pa.get("used_answer_key"),
                      limit=pa.get("limit"))
    if prep_state in ("running", "none"):
        return result("pending", note="Drafting…")
    if pa and pa.get("status"):
        return blank(pa["status"])
    return blank(f"No answer for “{f.label}” yet")


def document_path(cfg: Config, stored: str) -> Path | None:
    """A profile document's file on disk, only if it's inside profile/."""
    base = cfg.path("profile_dir").resolve()
    path = (base / stored.removeprefix("profile/")).resolve()
    return path if path.is_file() and path.is_relative_to(base) else None


def document_for(cfg: Config, kind: str, role: dict[str, Any] | str | None) -> Path | None:
    prof = profile.load_profile(cfg)
    if kind == "resume":
        _, stored = profile.resume_for(prof, role)
    elif kind in ("transcript", "cover_letter"):
        stored = profile.get(prof, f"documents.{kind}") or ""
    else:
        return None
    return document_path(cfg, stored) if stored else None


# --- after the confirmation page ---------------------------------------------------------------------------

def record_submitted(cfg: Config, conn: sqlite3.Connection, role_id: str, values: list[dict[str, Any]],
                     page_url: str, now: datetime | None = None) -> dict[str, Any]:
    """Log the application (status Applied) with the answers that were on the form when I submitted it."""
    role = roles.get_role(conn, role_id)
    if role is None:
        raise ValueError(f"No role {role_id}")
    prof = profile.load_profile(cfg)

    def pick(r: dict[str, Any]) -> str | None:
        variant, path = profile.resume_for(prof, r)
        return profile.resume_label(variant) if path else None

    app = applications.create(conn, {"role_id": role_id, "notes": f"Logged by the extension from {page_url}"},
                              now=now, resume_picker=pick)
    rows = [(app["id"], str(v.get("key") or ""), clean_label(str(v.get("label") or "")), str(v.get("value") or ""),
             str(v.get("source") or "")) for v in values if str(v.get("value") or "").strip()]
    with transaction(conn):
        conn.execute("DELETE FROM application_answers WHERE application_id = ?", (app["id"],))
        conn.executemany("INSERT INTO application_answers (application_id, key, label, value, source, at) "
                         "VALUES (?, ?, ?, ?, ?, ?)", [(*r, now_iso(now)) for r in rows])
    return applications.get(conn, app["id"]) | {"answers_saved": len(rows)}


def submitted_answers(conn: sqlite3.Connection, app_id: int) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(
        "SELECT key, label, value, source FROM application_answers WHERE application_id = ? ORDER BY id", (app_id,))]



# --- Workday accounts and form captures (Phase 11) ------------------------------------------------------

def record_workday_account(conn: sqlite3.Connection, url: str, company: str | None, now: datetime | None = None) -> dict[str, Any]:
    """A Workday site I've signed in to: the host and tenant from the URL, never anything about the login."""
    p = urlparse(url)
    host = (p.hostname or "").lower()
    if "myworkday" not in host:
        raise ValueError("Not a Workday site")
    parts = [x for x in p.path.split("/") if x]
    tenant = parts[1] if parts and re.fullmatch(r"[a-z]{2}-[A-Z]{2}", parts[0]) and len(parts) > 1 else (parts[0] if parts else "")
    conn.execute("""INSERT INTO workday_accounts (host, tenant, company, first_seen, last_seen) VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT (host, tenant) DO UPDATE SET last_seen = excluded.last_seen,
                    company = COALESCE(excluded.company, workday_accounts.company)""",
                 (host, tenant, company, now_iso(now), now_iso(now)))
    return {"host": host, "tenant": tenant, "company": company}


def workday_accounts(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute("SELECT * FROM workday_accounts ORDER BY last_seen DESC")]


def save_capture(cfg: Config, url: str, html: str, now: datetime | None = None) -> Path:
    """A form page saved from the side panel (values already stripped) to build fill rules from.
    Goes to logs/captures/ (gitignored): a page can still show my name in its header."""
    if len(html) > 5_000_000:
        raise ValueError("Page too large to save")
    host = re.sub(r"[^a-z0-9.-]+", "-", (urlparse(url).hostname or "page").lower())
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%d-%H%M%S")
    out = cfg.path("logs_dir") / "captures" / f"{host}-{stamp}.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(f"<!-- captured from {url} -->\n{html}")
    return out
