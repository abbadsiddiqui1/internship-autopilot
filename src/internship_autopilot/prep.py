"""Application prep (SPEC §10): collect the form's questions and the job/company facts, copy standard
and eligibility answers straight from my profile, and draft tailored answers for the rest. Drafts use
only my profile, my saved answers and the posting/company facts; missing facts become
[NEEDS YOUR INPUT: ...]. Nothing here ever submits anything."""
import asyncio
import difflib
import json
import re
import sqlite3
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from html import unescape
from typing import Any, Protocol
from urllib.parse import parse_qs, urlparse

from selectolax.lexbor import LexborHTMLParser

from . import ats, classify, profile
from .classify import COMPANY_SITE, system_of
from .config import Config
from .db import now_iso
from .http import PoliteClient

NEEDS = "[NEEDS YOUR INPUT: {}]"
NEEDS_RE = re.compile(r"\[NEEDS YOUR INPUT: ([^\]]+)\]")
DEFAULT_LIMIT = 1000
SIMILARITY_FLAG = 0.60
PAGE_CACHE_DAYS = 30


@dataclass
class Question:
    id: str
    label: str
    required: bool
    type: str  # text | textarea | file | select | multi_select | hidden
    options: list[str] = field(default_factory=list)
    description: str = ""
    section: str = "application"  # application | eeo
    limit: int | None = None
    word_limit: int | None = None


# --- question sources -------------------------------------------------------------------------------

GH_TYPES = {"input_text": "text", "textarea": "textarea", "input_file": "file", "input_hidden": "hidden",
            "multi_value_single_select": "select", "multi_value_multi_select": "multi_select"}


def html_to_text(html: str) -> str:
    if not html:
        return ""
    tree = LexborHTMLParser(unescape(html))
    for t in tree.css("script, style"):
        t.decompose()
    text = tree.body.text(separator="\n") if tree.body else tree.text(separator="\n")
    return re.sub(r"\n\s*\n+", "\n\n", re.sub(r"[ \t]+", " ", text)).strip()


def limits(text: str) -> tuple[int | None, int | None]:
    chars = re.search(r"(?i)(\d[\d,]*)\s*(?:characters|chars)\b", text or "")
    words = re.search(r"(?i)(\d[\d,]*)\s*words?\b", text or "")
    return (int(chars.group(1).replace(",", "")) if chars else None,
            int(words.group(1).replace(",", "")) if words else None)


def parse_greenhouse(job: dict[str, Any]) -> list[Question]:
    out: list[Question] = []

    def add(q: dict[str, Any], section: str) -> None:
        fields = q.get("fields") or []
        if not fields:
            return
        main = next((f for f in fields if f["type"] != "textarea"), fields[0]) if len(fields) > 1 else fields[0]
        qtype = GH_TYPES.get(main["type"], "text")
        if qtype == "hidden":
            return
        desc = html_to_text(q.get("description") or "")
        ch, wd = limits(f"{q.get('label', '')} {desc}")
        out.append(Question(id=main["name"], label=q.get("label", "").strip(), required=bool(q.get("required")),
                            type=qtype, options=[v["label"] for v in main.get("values") or []], description=desc,
                            section=section, limit=ch, word_limit=wd))

    for q in job.get("questions") or []:
        add(q, "application")
    for q in job.get("location_questions") or []:
        add(q, "application")
    for block in job.get("compliance") or []:
        for q in block.get("questions") or []:
            add(q, "eeo")
    demo = job.get("demographic_questions") or {}
    for q in demo.get("questions") or []:
        out.append(Question(id=str(q.get("id")), label=q.get("label", ""), required=bool(q.get("required")),
                            type="multi_select" if q.get("type") == "multi_value_multi_select" else "select",
                            options=[a.get("label", "") for a in q.get("answer_options") or []], section="eeo"))
    return out


def parse_lever_apply(html: str) -> list[Question]:
    tree = LexborHTMLParser(html)
    out: list[Question] = []
    for li in tree.css("li.application-question"):
        label_el = li.css_first(".application-label")
        if label_el is None:
            continue
        label = re.sub(r"\s*✱\s*$", "", label_el.text(strip=True)).strip()
        inputs = li.css("input, textarea, select")
        visible = [i for i in inputs if i.attributes.get("type") != "hidden"]
        if not visible:
            continue
        first = visible[0]
        kind = first.tag if first.tag in ("textarea", "select") else first.attributes.get("type") or "text"
        qtype = {"textarea": "textarea", "select": "select", "file": "file", "checkbox": "multi_select",
                 "radio": "select"}.get(kind, "text")
        if qtype == "select" and first.tag == "select":
            options = [o.text(strip=True) for o in first.css("option") if o.attributes.get("value")]
        elif qtype in ("multi_select", "select"):
            options = [i.attributes.get("value") or "" for i in visible]
        else:
            options = []
        desc_el = li.css_first(".application-description, .description")
        desc = desc_el.text(strip=True) if desc_el else ""
        ch, wd = limits(f"{label} {desc}")
        out.append(Question(id=first.attributes.get("name") or label, label=label,
                            required=li.css_first(".required") is not None, type=qtype, options=options,
                            description=desc, limit=ch, word_limit=wd))
    return out


def lever_description(posting: dict[str, Any]) -> str:
    parts = [posting.get("openingPlain") or "", posting.get("descriptionBodyPlain") or posting.get("descriptionPlain") or ""]
    for lst in posting.get("lists") or []:
        parts.append(f"{lst.get('text', '')}\n{html_to_text(lst.get('content', ''))}")
    parts.append(posting.get("additionalPlain") or "")
    return "\n\n".join(p.strip() for p in parts if p.strip())


# The checklist shown when a system's questions need an account or JavaScript (SPEC §10 step 1).
CHECKLIST_QUESTIONS = [
    Question("first_name", "First name", True, "text"), Question("last_name", "Last name", True, "text"),
    Question("email", "Email", True, "text"), Question("phone", "Phone", True, "text"),
    Question("location", "Current location (city, state)", True, "text"),
    Question("resume", "Resume/CV", True, "file"), Question("transcript", "Unofficial transcript", False, "file"),
    Question("linkedin", "LinkedIn profile", False, "text"), Question("github", "GitHub", False, "text"),
    Question("school", "School", True, "text"), Question("degree", "Degree", True, "text"),
    Question("major", "Major / field of study", True, "text"), Question("graduation", "Expected graduation date", True, "text"),
    Question("gpa", "GPA", False, "text"),
    Question("authorized", "Are you legally authorized to work in the United States?", True, "select", ["Yes", "No"]),
    Question("sponsorship", "Will you now or in the future require visa sponsorship?", True, "select", ["Yes", "No"]),
    Question("relocate", "Are you willing to relocate?", False, "select", ["Yes", "No"]),
    Question("how_heard", "How did you hear about this role?", False, "text"),
]


@dataclass
class Posting:
    source: str  # greenhouse | lever | checklist
    questions: list[Question]
    description: str
    description_url: str
    company_texts: list[tuple[str, str]] = field(default_factory=list)  # (url, text)
    note: str = ""
    apply_url: str = ""  # where Apply opens, when it isn't the role's own link


def greenhouse_ids(url: str) -> tuple[str | None, str | None]:
    p = urlparse(url)
    qs = parse_qs(p.query)
    m = re.search(r"greenhouse\.io/(?!embed)([A-Za-z0-9_-]+)/jobs/(\d+)", url)
    if m:
        return m.group(1), m.group(2)
    if "for" in qs and "token" in qs:
        return qs["for"][0], qs["token"][0]
    if "gh_jid" in qs:
        return None, qs["gh_jid"][0]
    return None, None


GH_HOST_NOISE = {"www", "careers", "career", "jobs", "job", "com", "org", "io", "ai", "co", "net"}


def greenhouse_token_guesses(role: dict[str, Any]) -> list[str]:
    """Board names to try for a company site that builds its own Greenhouse form (Nintendo, Roku, Waymo):
    usually the company's name, sometimes a word of its site's address."""
    out: list[str] = []
    name = re.sub(r"[^a-z0-9 ]+", "", role["company"].lower())
    out += [name.replace(" ", ""), name.split(" ")[0] if name else ""]
    for label in (urlparse(role["url"]).hostname or "").lower().split("."):
        if label not in GH_HOST_NOISE:
            out += [label, label.removeprefix("with").removeprefix("we").removesuffix("careers")]
    return [t for t in dict.fromkeys(out) if len(t) >= 2]


async def fetch_posting(http: PoliteClient, conn: sqlite3.Connection, role: dict[str, Any]) -> Posting:
    url = role["url"]
    system = role["system"]
    if system == "Greenhouse":
        token, job_id = greenhouse_ids(url)
        apply_url = ""
        if job_id and not token:
            page = await http.fetch_page(url)
            boards = [b for b in ats.detect_boards(page.body) if b.system == "Greenhouse"]
            token = boards[0].token if boards else None
            if not token:
                # The site draws its own form, which the extension can't fill: find the board through
                # Greenhouse's public API, and apply on Greenhouse's own copy of the form instead.
                for guess in greenhouse_token_guesses(role):
                    st, _ = await http.get_json(f"https://boards-api.greenhouse.io/v1/boards/{guess}/jobs/{job_id}")
                    if st == 200:
                        token = guess
                        break
            if token:
                apply_url = f"https://job-boards.greenhouse.io/embed/job_app?for={token}&token={job_id}"
        if token and job_id:
            status, job = await http.get_json(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs/{job_id}?questions=true")
            if status == 200 and isinstance(job, dict):
                texts = []
                _, board = await http.get_json(f"https://boards-api.greenhouse.io/v1/boards/{token}")
                if isinstance(board, dict) and board.get("content"):
                    texts.append((f"https://job-boards.greenhouse.io/{token}", html_to_text(board["content"])))
                return Posting("greenhouse", parse_greenhouse(job), html_to_text(job.get("content", "")),
                               job.get("absolute_url") or url, texts, apply_url=apply_url)
            note = f"Greenhouse API returned HTTP {status} for this job (it may have closed)"
        else:
            note = "Couldn't find the Greenhouse board for this link"
        return Posting("checklist", list(CHECKLIST_QUESTIONS), "", url, note=note)
    if system == "Lever":
        m = re.search(r"jobs(?:\.eu)?\.lever\.co/([^/]+)/([0-9a-f-]{36})", url)
        if m:
            token, pid = m.groups()
            page = await http.fetch_page(f"https://jobs.lever.co/{token}/{pid}/apply", max_bytes=3_000_000)
            questions = parse_lever_apply(page.body) if page.status == 200 else []
            status, posting = await http.get_json(f"https://api.lever.co/v0/postings/{token}/{pid}")
            desc = lever_description(posting) if status == 200 and isinstance(posting, dict) else ""
            if questions:
                return Posting("lever", questions, desc, f"https://jobs.lever.co/{token}/{pid}")
        return Posting("checklist", list(CHECKLIST_QUESTIONS), "", url,
                       note="Couldn't read the Lever form; showing the standard checklist")
    # Ashby, Workday and others need an account or JavaScript to show their questions.
    desc = ""
    page = await http.fetch_page(url)
    if page.status == 200 and "html" in page.content_type:
        desc = html_to_text(page.body)[:12000]
    return Posting("checklist", list(CHECKLIST_QUESTIONS), desc, url,
                   note=f"{system} forms need an account or JavaScript; showing the fields most forms ask")


async def about_page(http: PoliteClient, conn: sqlite3.Connection, role: dict[str, Any],
                     now: datetime) -> tuple[str, str] | None:
    """One page from the company's own site (About / mission), fetched once and cached 30 days."""
    domains: list[str] = []
    if system_of(role["url"]) == COMPANY_SITE:
        domains.append(urlparse(role["url"]).hostname or "")
    from .companies import norm

    for co in conn.execute("SELECT name, working_link FROM companies WHERE working_link != ''"):
        if norm(co["name"]) == norm(role["company"]) and system_of(co["working_link"]) == COMPANY_SITE:
            domains.append(urlparse(co["working_link"]).hostname or "")
    for host in dict.fromkeys(d.removeprefix("careers.").removeprefix("jobs.") for d in domains if d):
        for path in ("/about", "/about-us", "/company", "/mission"):
            url = f"https://{host}{path}"
            row = conn.execute("SELECT * FROM ats_cache WHERE system = 'page' AND token = ?", (url,)).fetchone()
            if row and datetime.fromisoformat(row["fetched_at"]) > now - timedelta(days=PAGE_CACHE_DAYS):
                if row["http_status"] == 200 and row["body"]:
                    return url, row["body"]
                continue
            page = await http.fetch_page(url)
            text = html_to_text(page.body)[:8000] if page.status == 200 else ""
            conn.execute("INSERT OR REPLACE INTO ats_cache (system, token, fetched_at, http_status, body) "
                         "VALUES ('page', ?, ?, ?, ?)", (url, now_iso(now), page.status or 0, text))
            if text:
                return url, text
    return None


# --- standard and eligibility answers (copied, never drafted) ------------------------------------------

ELIGIBILITY = {"eligibility.authorized_to_work_us", "eligibility.needs_sponsorship", "eligibility.age_18_or_over",
               "eligibility.us_person_status", "education.gpa", "education.graduation",
               "education.graduation_month", "education.graduation_year"}

STANDARD_RULES: list[tuple[str, str]] = [
    (r"\b(hispanic|latino|latinx)\b", "eeo.hispanic_latino"),
    (r"\b(race|ethnicity|ethnic)\b", "eeo.race_ethnicity"),
    (r"\b(gender|sex)\b", "eeo.gender"),
    (r"veteran", "eeo.veteran"),
    (r"disabilit", "eeo.disability"),
    (r"sexual orientation|transgender", "eeo.other"),
    (r"u\.?\s?s\.? persons?\b|export control|\bitar\b|\bear\b|deemed export", "eligibility.us_person_status"),
    (r"sponsor", "eligibility.needs_sponsorship"),
    (r"authori[sz]ed to work|legally (authorized|eligible|permitted)|work authori|eligible to work", "eligibility.authorized_to_work_us"),
    (r"\b18\b|years of age|your age|over the age", "eligibility.age_18_or_over"),
    (r"^country( of (residence|citizenship))?$|^(current )?country$", "contact.country"),
    (r"^city$", "contact.city"), (r"^state(/province)?$|^province$", "contact.state"),
    (r"^(street )?address( line 1)?$", "contact.address"), (r"^(postal|zip)( code)?$|^postcode$", "contact.postal_code"),
    (r"(currently|presently)? ?(based|located|living|reside) in the (united states|u\.?s\.?a?\.?)\b|^(do|are) you (currently )?(live|reside) in the (us|united states)",
     "contact.in_us"),
    (r"^location$|current location|(?<!mail )(?<!e-mail )\baddress|where are you (located|based)|\bcity\b", "location"),
    (r"relocat", "eligibility.willing_to_relocate"),
    (r"on-?site|in[- ]person|in[- ](the|our)?\s*office|days\s*(/|per|a|each)\s*week|hybrid|\bour \w[\w ]* office", "eligibility.onsite_ok"),
    (r"preferred (first )?name", "contact.preferred_name"),
    (r"first name", "contact.first_name"),
    (r"last name|surname|family name", "contact.last_name"),
    (r"^(full )?name$|^legal name", "full_name"),
    (r"e-?mail", "contact.email"),
    (r"phone|mobile number", "contact.phone"),
    (r"linkedin", "contact.linkedin"),
    (r"github", "contact.github"),
    (r"portfolio|personal (web)?site|^website", "contact.portfolio"),
    (r"cover letter", "documents.cover_letter"),
    (r"transcript", "documents.transcript"),
    (r"resume|\bcv\b", "documents.resume"),
    (r"\bgpa\b|grade point", "education.gpa"),
    (r"graduat", "education.graduation"),
    (r"(what )?year are you|class standing|current year|year in school", "education.class_standing"),
    (r"(university|college|school).*(attend|current)|^(school|university|college)( name)?$", "education.school"),
    (r"\bmajor\b|field of study|area of study", "education.major"),
    (r"\bminor\b", "education.minor"),
    (r"degree", "education.degree"),
    (r"current (company|employer)|^org$", "current_company"),
    (r"(available|availability|start date|when can you start)", "eligibility.availability"),
    (r"how did you (hear|find|learn)|where did you (hear|find)|referral source", "answers.how_heard"),
]

KNOWN_RULES: list[tuple[str, str]] = [
    (r"why (do you want|are you interested|.*interest)|why (us|this company|this role|join)|what (excites|interests|draws) you|"
     r"why .* (want to|like to) work", "why_company"),
    (r"not (on|in|listed on) your (resume|cv)|isn.t on your resume", "not_on_resume"),
    (r"proud|favorite project|project you.*(built|worked)", "proudest_project"),
    (r"unique|stand out|sets you apart|what makes you", "what_makes_me_unique"),
]


def plain(label: str) -> str:
    """Lowercase without accents, so "Résumé" matches the rules for "resume"."""
    return "".join(c for c in unicodedata.normalize("NFKD", label) if not unicodedata.combining(c)).lower().strip()


def standard_key(q: Question) -> str | None:
    text = plain(q.label)
    for pattern, key in STANDARD_RULES:
        if re.search(pattern, text):
            if key == "eligibility.availability" and (q.type == "textarea" or re.match(r"how (many|long)|are you", text)
                                                      or "additional" in text):
                return None  # essays, "how many months…" and yes/no availability questions aren't a list of terms
            return key
    if q.section == "eeo":
        return "eeo.other"
    return None


def known_key(q: Question) -> str | None:
    text = plain(q.label)
    return next((key for pattern, key in KNOWN_RULES if re.search(pattern, text)), None)


def _yes_no(value: bool, options: list[str]) -> str | None:
    want = "yes" if value else "no"
    for o in options:
        if re.match(rf"(?i)\s*{want}\b", o):
            return o
    return None


SEASONS = {"december": "Winter", "january": "Winter", "february": "Winter", "march": "Spring", "april": "Spring",
           "may": "Spring", "june": "Summer", "july": "Summer", "august": "Summer", "september": "Fall",
           "october": "Fall", "november": "Fall"}


def _pick_gpa(gpa: str, options: list[str]) -> str | None:
    """Match a GPA to range options like '3.6 - 4.0', '4.0 or above', '3.0 or below'."""
    try:
        g = float(str(gpa).split("/")[0])
    except ValueError:
        return None
    for o in options:
        nums = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", o)]
        low = o.lower()
        if len(nums) == 2 and nums[0] <= g <= nums[1]:
            return o
        if len(nums) == 1 and (("above" in low or "+" in o or "higher" in low) and g >= nums[0]
                               or ("below" in low or "under" in low or "less" in low) and g <= nums[0]
                               or not re.search(r"above|below|under|less|higher|\+", low) and g == nums[0]):
            return o
    return None


MONTH_ABBR = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


def _month_no(word: str) -> int | None:
    w = word.lower()[:3]
    return MONTH_ABBR.index(w) + 1 if w in MONTH_ABBR else None


def _in_range_option(month: int, year: int, o: str) -> bool:
    """'May - Aug 2028', 'Jan 2029 or later', '2029 or later', 'Before May 2027'."""
    low = o.lower()
    if m := re.search(r"([a-z]{3,})\.?\s*[-–]\s*([a-z]{3,})\.?\s*(\d{4})", low):
        a, b = _month_no(m.group(1)), _month_no(m.group(2))
        return bool(a and b) and int(m.group(3)) == year and a <= month <= b
    if m := re.search(r"(?:([a-z]{3,})\.?\s+)?(\d{4})\s*(?:or|and)\s*(?:later|after)", low):
        start = (int(m.group(2)), (_month_no(m.group(1)) or 1) if m.group(1) else 1)
        return (year, month) >= start
    if m := re.search(r"before\s+(?:([a-z]{3,})\.?\s+)?(\d{4})", low):
        end = (int(m.group(2)), (_month_no(m.group(1)) or 1) if m.group(1) else 1)
        return (year, month) < end
    return False


def _pick_graduation(month: str, year: str, options: list[str]) -> str | None:
    m = str(month).strip().lower()
    for candidate in (f"{month} {year}", f"{SEASONS.get(m, '')} {year}"):
        hit = _pick(candidate.strip(), options) if candidate.strip() else None
        if hit:
            return hit
    month_no, year_no = _month_no(m) if m else None, int(year) if str(year).isdigit() else None
    if month_no and year_no:
        ranged = [o for o in options if _in_range_option(month_no, year_no, o)]
        if len(ranged) == 1:
            return ranged[0]
    return _pick(str(year), options)


MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]


def month_name(value: Any) -> str:
    """'05', '5', 'may' or 'May' -> 'May' (forms want month names; the profile may hold numbers)."""
    v = str(value or "").strip()
    if v.isdigit() and 1 <= int(v) <= 12:
        return MONTHS[int(v) - 1]
    return next((m for m in MONTHS if v and m.lower().startswith(v.lower()[:3])), v)


def degree_family(value: str) -> str:
    v = value.lower().replace(".", "")
    for pattern, family in ((r"\bbachelor|^b ?(s|a|eng|sc)\b", "Bachelor"), (r"\bmaster|^m ?(s|a|eng|sc|ba)\b", "Master"),
                            (r"\bph ?d|doctor", "Doctor"), (r"\bassociate", "Associate"), (r"high school", "High School")):
        if re.search(pattern, v):
            return family
    return ""


def pick_degree(value: str, options: list[str]) -> str | None:
    """'Bachelor of Science' -> "Bachelor's Degree" / 'Bachelor of Science (BS)' when that's the form's option."""
    exact = _pick(value, options)
    if exact:
        return exact
    family = degree_family(value)
    hits = [o for o in options if family and family.lower() in o.lower()]
    if len(hits) > 1:  # "Bachelor of Arts" vs "Bachelor of Science": use the subject words too
        subject = [w for w in re.findall(r"[a-z]+", value.lower()) if w not in ("of", "bachelor", "bachelors", "degree")]
        narrowed = [o for o in hits if subject and all(w in o.lower() for w in subject)]
        hits = narrowed or [o for o in hits if re.search(r"(?i)degree$|^bachelor'?s$", o.strip())] or hits
    return hits[0] if len(hits) == 1 else None


US_STATES = dict(zip(
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA "
    "RI SC SD TN TX UT VT VA WA WV WI WY".split(),
    ["Alabama", "Alaska", "Arizona", "Arkansas", "California", "Colorado", "Connecticut", "Delaware", "District of Columbia",
     "Florida", "Georgia", "Hawaii", "Idaho", "Illinois", "Indiana", "Iowa", "Kansas", "Kentucky", "Louisiana", "Maine",
     "Maryland", "Massachusetts", "Michigan", "Minnesota", "Mississippi", "Missouri", "Montana", "Nebraska", "Nevada",
     "New Hampshire", "New Jersey", "New Mexico", "New York", "North Carolina", "North Dakota", "Ohio", "Oklahoma",
     "Oregon", "Pennsylvania", "Rhode Island", "South Carolina", "South Dakota", "Tennessee", "Texas", "Utah", "Vermont",
     "Virginia", "Washington", "West Virginia", "Wisconsin", "Wyoming"], strict=True))
US_NAMES = ("United States", "United States of America", "USA", "US", "U.S.")


def place_names(key: str, value: str) -> list[str]:
    """The ways forms spell my state or country: 'TX' / 'Texas', 'United States' / 'United States of America' / 'USA'."""
    v = value.strip()
    if key == "contact.state":
        full = US_STATES.get(v.upper())
        abbr = next((a for a, n in US_STATES.items() if n.lower() == v.lower()), None)
        return [x for x in (v, full, abbr) if x]
    if v.lower() in (n.lower() for n in US_NAMES):
        return [v, *(n for n in US_NAMES if n.lower() != v.lower())]
    return [v]


def _option_core(o: str) -> str:
    """'United States +1' -> 'united states'; '(Optional)' style suffixes dropped."""
    return re.sub(r"\s*(\+\d[\d-]*|\([^)]*\))\s*$", "", o.lower()).strip()


def _pick(text: str, options: list[str]) -> str | None:
    t = text.lower().strip()
    if not t:
        return None
    for test in (lambda o: o.lower().strip() == t, lambda o: _option_core(o) == t,
                 lambda o: re.match(rf"{re.escape(t)}\b", o.lower().strip()) is not None,
                 lambda o: t in o.lower() or o.lower() in t):
        hits = list(dict.fromkeys(o for o in options if test(o)))
        if hits:  # strictest test that matches wins; two different matches is ambiguous, never a guess
            return hits[0] if len(hits) == 1 else None
    return None


def standard_answer(key: str, q: Question, prof: dict[str, Any], answers: dict[str, Any],
                    role: dict[str, Any] | str | None = None) -> dict[str, Any]:
    """Copy the exact profile value (never reworded). Returns {value, source, missing}."""
    g = profile.get
    source = key
    value: Any = None
    if key == "full_name":
        value = " ".join(x for x in (g(prof, "contact.first_name"), g(prof, "contact.last_name")) if x)
        source = "contact.first_name + contact.last_name"
    elif key == "location":
        value = ", ".join(x for x in (g(prof, "contact.city"), g(prof, "contact.state")) if x)
        source = "contact.city + contact.state"
    elif key == "contact.portfolio":
        # No portfolio site: my GitHub is my portfolio.
        value = g(prof, "contact.portfolio") or g(prof, "contact.github")
        source = "contact.portfolio" if g(prof, "contact.portfolio") else "contact.github"
    elif key == "education.graduation":
        m, y = month_name(g(prof, "education.graduation_month")), g(prof, "education.graduation_year")
        value = f"{m} {y}".strip() if y else ""
        source = "education.graduation_month + education.graduation_year"
    elif key == "education.gpa":
        gpa, scale = g(prof, "education.gpa"), g(prof, "education.gpa_scale")
        if profile.is_empty(gpa):
            value = ""
        elif q.type == "select" or profile.is_empty(scale):
            value = str(gpa)
        else:
            value = f"{gpa} / {scale}"
    elif key == "eligibility.needs_sponsorship":
        now_, fut = g(prof, "eligibility.needs_sponsorship_now"), g(prof, "eligibility.needs_sponsorship_future")
        asks_future = re.search(r"(?i)future|ever|at any time", q.label)
        if not asks_future:
            value = now_
        elif now_ is None or fut is None:
            value = None  # both answers needed; never guessed
        else:
            value = bool(now_) or bool(fut)
        source = "eligibility.needs_sponsorship_now/_future"
    elif key == "eligibility.availability":
        terms = g(prof, "eligibility.available_terms") or []
        frm, to = g(prof, "eligibility.available_from"), g(prof, "eligibility.available_to")
        value = ", ".join(terms) + (f" ({frm} to {to})" if frm and to else "")
        source = "eligibility.available_terms/from/to"
    elif key == "contact.in_us":
        country = str(g(prof, "contact.country") or "").strip().lower()
        value = None if not country else country in ("united states", "united states of america", "usa", "us", "u.s.")
        source = "contact.country"
    elif key == "answers.how_heard":
        value = answers.get("how_heard") or ""
        source = "answers.how_heard"
    elif key == "documents.resume":
        variant, path = profile.resume_for(prof, role)
        value = f"Upload {path} ({profile.resume_label(variant)})" if path else ""
        source = f"documents.resumes.{variant}" if variant != "default" else "documents.resume"
    elif key.startswith("documents."):
        value = g(prof, key)
        if value:
            value = f"Upload {value}"
    elif key == "eeo.other":
        value = ""
    else:
        value = g(prof, key)

    if key.startswith("eeo."):
        # Blank means "Decline to answer" (SPEC §11).
        if profile.is_empty(value):
            decline = next((o for o in q.options if re.search(r"(?i)decline|don.t wish|prefer not|not to answer", o)), None)
            return {"value": decline or "Decline to answer", "source": f"{key} (blank)", "missing": None}

    if profile.is_empty(value):
        short = q.label if len(q.label) <= 60 else q.label[:57].rstrip() + "…"
        return {"value": NEEDS.format(f"{short} (add {source} to your profile)"), "source": source, "missing": source}

    if q.options and q.type in ("select", "multi_select"):
        yes_no = all(re.match(r"(?i)\s*(yes|no)\b", o) for o in q.options)
        if key == "education.gpa":
            picked = _pick_gpa(str(value), q.options)
        elif key == "education.graduation":
            picked = _pick_graduation(month_name(g(prof, "education.graduation_month")), g(prof, "education.graduation_year"), q.options)
        elif key == "eligibility.us_person_status" and yes_no:
            picked = _yes_no(str(value).strip().lower() not in ("none", "no"), q.options)
        elif isinstance(value, bool):
            picked = _yes_no(value, q.options)
        elif key == "education.degree":
            picked = pick_degree(str(value), q.options)
        elif key in ("contact.country", "contact.state"):
            picked = next((p for p in (_pick(v, q.options) for v in place_names(key, str(value))) if p), None)
        else:
            picked = _pick(str(value), q.options)
        if picked is None:
            shown = "Yes" if value is True else "No" if value is False else str(value)
            return {"value": NEEDS.format(f"pick the option for “{shown}” from: {' | '.join(q.options[:8])}"),
                    "source": source, "missing": f"{source} (no matching option)"}
        return {"value": picked, "source": source, "missing": None}
    if isinstance(value, bool):
        value = "Yes" if value else "No"
    return {"value": str(value), "source": source, "missing": None}


# --- Claude layer (mocked in tests) -------------------------------------------------------------------


class PrepLLM(Protocol):
    model: str

    def extract_facts(self, company: str, texts: list[tuple[str, str]]) -> list[dict[str, str]]: ...
    def classify(self, question: str, keys: dict[str, str]) -> str | None: ...
    def draft(self, request: dict[str, Any]) -> dict[str, Any]: ...
    def pick_bullets(self, job: str, bullets: list[str]) -> list[int]: ...
    def keywords(self, job: str) -> list[str]: ...


def enforce_limit(text: str, limit: int | None, word_limit: int | None) -> str:
    """Hard guarantee that a draft fits its field: cut at the last full sentence that fits."""
    if word_limit and len(text.split()) > word_limit:
        text = " ".join(text.split()[:word_limit])
    if limit and len(text) > limit:
        cut = text[:limit]
        end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "), cut.rfind(".\n"))
        text = cut[: end + 1] if end > limit * 0.5 else cut[: max(cut.rfind(" "), 1)].rstrip(",;: ")
    return text.strip()


def fits(text: str, limit: int | None, word_limit: int | None) -> bool:
    return (not limit or len(text) <= limit) and (not word_limit or len(text.split()) <= word_limit)


def similar_to_submitted(conn: sqlite3.Connection, role_id: str, text: str) -> dict[str, Any] | None:
    """Flag a draft more than 60% identical to an answer I submitted before. Uses the answers that were on
    the form when I submitted (recorded by the extension); for applications without them, that role's drafts."""
    best: dict[str, Any] | None = None

    def consider(prev: str, company: str, question: str | None) -> None:
        nonlocal best
        if len(prev) < 40:  # names, emails, Yes/No: not free-text answers
            return
        ratio = difflib.SequenceMatcher(None, text, prev).ratio()
        if ratio > SIMILARITY_FLAG and (best is None or ratio > best["ratio"]):
            best = {"ratio": round(ratio, 2), "company": company, "question": question}

    for app in conn.execute("SELECT id, role_id, company FROM applications WHERE role_id IS NOT NULL AND role_id != ?",
                            (role_id,)):
        sent = conn.execute("SELECT label, value FROM application_answers WHERE application_id = ?", (app["id"],)).fetchall()
        if sent:
            for a in sent:
                consider(a["value"] or "", app["company"], a["label"])
            continue
        row = conn.execute("SELECT drafts_json FROM prep WHERE role_id = ?", (app["role_id"],)).fetchone()
        for d in json.loads(row["drafts_json"] or "{}").get("answers", []) if row else []:
            consider(d.get("draft") or "", app["company"], d.get("label"))
    return best


def run_prep(cfg: Config, conn: sqlite3.Connection, role: dict[str, Any], posting: Posting,
             llm: PrepLLM | None, note: str = "", about: tuple[str, str] | None = None,
             now: datetime | None = None) -> dict[str, Any]:
    prof, answers = profile.load_profile(cfg), profile.load_answers(cfg)
    texts = [(posting.description_url, posting.description)] if posting.description else []
    texts += posting.company_texts + ([about] if about else [])
    facts = llm.extract_facts(role["company"], texts) if llm and texts else []
    answer_keys = {k: v for k, v in answers.items() if k != "other" and isinstance(v, str)}
    answer_keys.update({f"other.{k}": v for k, v in (answers.get("other") or {}).items()})
    profile_text = profile.as_text(prof)

    out_answers: list[dict[str, Any]] = []
    missing: list[str] = []
    for q in posting.questions:
        item: dict[str, Any] = {**asdict(q)}
        key = standard_key(q)
        if key:
            a = standard_answer(key, q, prof, answers, role)
            item.update(kind="standard", value=a["value"], source=a["source"], eligibility=key in ELIGIBILITY or
                        key == "eligibility.needs_sponsorship")
            if a["missing"]:
                missing.append(a["missing"])
            out_answers.append(item)
            continue
        if q.type == "file":
            item.update(kind="standard", value=NEEDS.format(f"upload for “{q.label}”"), source="documents")
            out_answers.append(item)
            continue
        if q.type in ("select", "multi_select"):
            picks = [o for o in q.options if any(o.lower() in str(x).lower() or str(x).lower() in o.lower()
                                                  for x in (prof["preferences"]["tech_interests"] + prof["preferences"]["role_ranking"]))]
            item.update(kind="choice", value=", ".join(picks) if picks else NEEDS.format(f"choose for “{q.label}”"),
                        source="preferences" if picks else None)
            if not picks:
                missing.append(q.label)
            out_answers.append(item)
            continue

        # Free text: known (matches a saved answer) or new; both are tailored drafts.
        k = known_key(q)
        if k is None and llm and answer_keys:
            k = llm.classify(q.label, {key: (v or "")[:200] for key, v in answer_keys.items()})
        item["kind"] = "known" if k and answer_keys.get(k) else "new"
        item["answer_key"] = k if item["kind"] == "known" else None
        limit = q.limit or (DEFAULT_LIMIT if q.type == "textarea" else 300)
        item["limit"] = limit
        if llm is None:
            item.update(draft=None, review=True, used_facts=[],
                        status="Add ANTHROPIC_API_KEY to .env to draft this answer")
            out_answers.append(item)
            continue
        request = {
            "company": role["company"], "role": role["title"], "question": q.label, "description": q.description,
            "limit": limit, "word_limit": q.word_limit, "profile": profile_text,
            "saved_answer": answer_keys.get(k) if k else None, "saved_answer_key": item["answer_key"],
            "facts": facts, "job": posting.description[:8000], "note": note,
        }
        d = llm.draft(request)
        text = (d.get("answer") or "").strip()
        if not fits(text, limit, q.word_limit):
            d = llm.draft({**request, "too_long": len(text)})
            text = (d.get("answer") or "").strip()
        text = enforce_limit(text, limit, q.word_limit)
        used = [facts[i] for i in d.get("used_fact_ids", []) if isinstance(i, int) and 0 <= i < len(facts)]
        item.update(draft=text, review=True, chars=len(text), used_facts=used,
                    used_answer_key=item["answer_key"], similar=similar_to_submitted(conn, role["id"], text))
        missing += NEEDS_RE.findall(text)
        out_answers.append(item)

    choice = profile.resume_choice(prof, role)
    variant, resume_path = choice["variant"], choice["path"]
    bullets, kw_missing = [], []
    if llm and posting.description:
        from . import resumes  # the bullets this variant's resume shows

        pool = [b for section in ("experience", "projects") for e in resumes.entries(prof, section, variant)
                for b in e["bullets"]]
        if pool:
            idx = llm.pick_bullets(posting.description[:8000], pool)
            bullets = [pool[i] for i in dict.fromkeys(idx) if isinstance(i, int) and 0 <= i < len(pool)][:6]
        have = profile_text.lower()
        kw_missing = [k for k in llm.keywords(posting.description[:8000]) if k.lower() not in have][:15]

    result = {
        "role_id": role["id"], "company": role["company"], "title": role["title"], "url": role["url"],
        "source": posting.source, "note": posting.note, "regenerate_note": note, "apply_url": posting.apply_url,
        "created_at": now_iso(now), "model": llm.model if llm else None,
        "resume": {"variant": variant, "label": profile.resume_label(variant), "path": resume_path,
                   "reason": choice["reason"]},
        "facts": facts, "answers": out_answers, "resume_bullets": bullets, "missing_keywords": kw_missing,
        "missing": sorted(set(missing)), "profile_missing": profile.missing(prof, answers),
    }
    conn.execute(
        """INSERT OR REPLACE INTO prep (role_id, created_at, model, questions_json, drafts_json, missing_json)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (role["id"], result["created_at"], result["model"], json.dumps([asdict(q) for q in posting.questions]),
         json.dumps(result), json.dumps(result["missing"])))
    if reason := classify.extra_work([asdict(q) for q in posting.questions]):
        classify.demote(conn, role["id"], reason)
    return result


def load_prep(conn: sqlite3.Connection, role_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT drafts_json FROM prep WHERE role_id = ?", (role_id,)).fetchone()
    return json.loads(row["drafts_json"]) if row else None


async def prepare(cfg: Config, conn: sqlite3.Connection, role: dict[str, Any], llm: PrepLLM | None,
                  note: str = "") -> dict[str, Any]:
    now = datetime.now(UTC)
    async with PoliteClient(cfg) as http:
        posting = await fetch_posting(http, conn, role)
        about = await about_page(http, conn, role, now)
    return await asyncio.to_thread(run_prep, cfg, conn, role, posting, llm, note, about, now)
