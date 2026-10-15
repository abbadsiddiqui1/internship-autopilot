"""Public job-board APIs (SPEC §9.3): detect a careers page's application system and board token,
and count its open internships. Responses are cached 6 hours in ats_cache."""
import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from .db import now_iso
from .http import PoliteClient

INTERN_RE = re.compile(r"(?i)\b(intern(ship)?|co-?op|summer 20(26|27)|student)\b")
INTERNAL_RE = re.compile(r"(?i)\binternal\b")

# (system, regex over page HTML or a URL) -> token groups
TOKEN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("Greenhouse", re.compile(r"boards-api\.greenhouse\.io/v1/boards/([A-Za-z0-9_-]+)")),
    ("Greenhouse", re.compile(r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/embed/job_board(?:/js)?\?for=([A-Za-z0-9_-]+)")),
    ("Greenhouse", re.compile(r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?!embed\b)([A-Za-z0-9_-]+)")),
    ("Lever", re.compile(r"jobs(?:\.eu)?\.lever\.co/([A-Za-z0-9_.-]+)")),
    ("Ashby", re.compile(r"jobs\.ashbyhq\.com/([A-Za-z0-9_.%-]+)")),
    ("Workday", re.compile(r"([a-z0-9-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([A-Za-z0-9_-]+)")),
    ("Workable", re.compile(r"apply\.workable\.com/([A-Za-z0-9_-]+)")),
    ("Recruitee", re.compile(r"([a-z0-9-]+)\.recruitee\.com")),
    ("SmartRecruiters", re.compile(r"(?:jobs|careers)\.smartrecruiters\.com/([A-Za-z0-9_-]+)")),
    ("iCIMS", re.compile(r"([a-z0-9-]+)\.icims\.com")),
]
BAD_TOKENS = {"embed", "js", "v1", "jobs", "job", "api", "www", "careers", "static", "assets", "favicon.ico", "i18n"}
API_SYSTEMS = {"Greenhouse", "Lever", "Ashby", "Workday", "Workable", "Recruitee"}
CACHE_HOURS = 6


@dataclass(frozen=True)
class Board:
    system: str
    token: str  # Workday: "tenant|wdN|site"

    @property
    def url(self) -> str:
        if self.system == "Greenhouse":
            return f"https://job-boards.greenhouse.io/{self.token}"
        if self.system == "Lever":
            return f"https://jobs.lever.co/{self.token}"
        if self.system == "Ashby":
            return f"https://jobs.ashbyhq.com/{self.token}"
        if self.system == "Workday":
            tenant, wd, site = self.token.split("|")
            return f"https://{tenant}.{wd}.myworkdayjobs.com/{site}"
        if self.system == "Workable":
            return f"https://apply.workable.com/{self.token}"
        if self.system == "Recruitee":
            return f"https://{self.token}.recruitee.com"
        if self.system == "SmartRecruiters":
            return f"https://jobs.smartrecruiters.com/{self.token}"
        return ""


def detect_boards(text: str) -> list[Board]:
    """Every distinct board referenced in a page (links, iframes, scripts) or a URL, in order found."""
    found: list[Board] = []
    for system, rx in TOKEN_PATTERNS:
        for m in rx.finditer(text):
            if system == "Workday":
                tenant, wd, site = m.groups()
                if site.lower() in ("wday", "en-us"):
                    continue
                board = Board(system, f"{tenant}|{wd}|{site}")
            else:
                token = m.group(1)
                if token.lower() in BAD_TOKENS:
                    continue
                board = Board(system, token)
            if board not in found:
                found.append(board)
    return found


def is_internship(title: str) -> bool:
    return bool(INTERN_RE.search(title)) and not INTERNAL_RE.search(title)


# --- fetchers: return (http_status, list of {title, url, location}) or None jobs when no such board ---

async def _greenhouse(http: PoliteClient, token: str) -> tuple[int, list[dict] | None]:
    status, data = await http.get_json(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs")
    if status != 200 or not isinstance(data, dict):
        return status, None
    return status, [{"title": j.get("title", ""), "url": j.get("absolute_url", ""),
                     "location": (j.get("location") or {}).get("name", "")} for j in data.get("jobs", [])]


async def greenhouse_board_name(http: PoliteClient, conn: sqlite3.Connection, token: str,
                                now: datetime | None = None) -> str | None:
    """The board's display name (used to confirm a guessed token). Cached like board_jobs."""
    now = now or datetime.now(UTC)
    row = conn.execute("SELECT * FROM ats_cache WHERE system = 'Greenhouse name' AND token = ?", (token,)).fetchone()
    if row and datetime.fromisoformat(row["fetched_at"]) > now - timedelta(hours=CACHE_HOURS):
        return row["body"]
    try:
        status, data = await http.get_json(f"https://boards-api.greenhouse.io/v1/boards/{token}")
    except Exception:  # noqa: BLE001
        status, data = 0, None
    name = data.get("name") if status == 200 and isinstance(data, dict) else None
    conn.execute("INSERT OR REPLACE INTO ats_cache (system, token, fetched_at, http_status, body) VALUES (?, ?, ?, ?, ?)",
                 ("Greenhouse name", token, now_iso(now), status, name))
    return name


async def _lever(http: PoliteClient, token: str) -> tuple[int, list[dict] | None]:
    for host in ("api.lever.co", "api.eu.lever.co"):
        jobs: list[dict] = []
        skip, status = 0, 0
        while True:
            status, data = await http.get_json(f"https://{host}/v0/postings/{token}?mode=json&skip={skip}&limit=100")
            if status != 200 or not isinstance(data, list):
                break
            jobs += [{"title": p.get("text", ""), "url": p.get("hostedUrl", ""),
                      "location": (p.get("categories") or {}).get("location", "")} for p in data]
            if len(data) < 100:
                return status, jobs
            skip += 100
        if status == 200:
            return status, jobs
    return status, None


async def _ashby(http: PoliteClient, token: str) -> tuple[int, list[dict] | None]:
    status, data = await http.get_json(f"https://api.ashbyhq.com/posting-api/job-board/{token}")
    if status != 200 or not isinstance(data, dict) or "jobs" not in data:
        return status, None
    return status, [{"title": j.get("title", ""), "url": j.get("jobUrl", ""), "location": j.get("location", "")}
                    for j in data["jobs"] if j.get("isListed", True) is not False]


async def _workday(http: PoliteClient, token: str) -> tuple[int, list[dict] | None]:
    """Undocumented: limit above 20 returns an empty list with HTTP 200, so page by 20."""
    tenant, wd, site = token.split("|")
    base = f"https://{tenant}.{wd}.myworkdayjobs.com"
    jobs: list[dict] = []
    offset, total, status = 0, None, 0
    while total is None or offset < total:
        status, data = await http.post_json(
            f"{base}/wday/cxs/{tenant}/{site}/jobs",
            {"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": "intern"},
            headers={"Accept-Language": "en-US"})
        if status != 200 or not isinstance(data, dict):
            return status, (jobs or None)
        if total is None:
            total = int(data.get("total") or 0)
        posts = data.get("jobPostings") or []
        jobs += [{"title": p.get("title", ""), "url": f"{base}/{site}{p.get('externalPath', '')}",
                  "location": p.get("locationsText", "")} for p in posts]
        if not posts:
            break
        offset += 20
        if offset >= 400:  # searchText already narrows to interns; don't crawl huge boards
            break
    return status, jobs


async def _workable(http: PoliteClient, token: str) -> tuple[int, list[dict] | None]:
    status, data = await http.get_json(f"https://apply.workable.com/api/v1/widget/accounts/{token}?details=true")
    if status != 200 or not isinstance(data, dict):
        return status, None
    return status, [{"title": j.get("title", ""), "url": j.get("url") or j.get("shortlink", ""),
                     "location": j.get("city", "")} for j in data.get("jobs", [])]


async def _recruitee(http: PoliteClient, token: str) -> tuple[int, list[dict] | None]:
    status, data = await http.get_json(f"https://{token}.recruitee.com/api/offers/")
    if status != 200 or not isinstance(data, dict):
        return status, None
    return status, [{"title": o.get("title", ""), "url": o.get("careers_url", ""), "location": o.get("location", "")}
                    for o in data.get("offers", [])]


FETCHERS = {"Greenhouse": _greenhouse, "Lever": _lever, "Ashby": _ashby, "Workday": _workday,
            "Workable": _workable, "Recruitee": _recruitee}


async def board_jobs(http: PoliteClient, conn: sqlite3.Connection, board: Board,
                     now: datetime | None = None) -> list[dict] | None:
    """All jobs on a board (None if the board doesn't exist or the API failed). Cached 6 hours."""
    if board.system not in FETCHERS:
        return None
    now = now or datetime.now(UTC)
    row = conn.execute("SELECT * FROM ats_cache WHERE system = ? AND token = ?", (board.system, board.token)).fetchone()
    if row and datetime.fromisoformat(row["fetched_at"]) > now - timedelta(hours=CACHE_HOURS):
        return json.loads(row["body"]) if row["body"] else None
    try:
        status, jobs = await FETCHERS[board.system](http, board.token)
    except Exception:  # noqa: BLE001 - an API hiccup never fails a run (SPEC §9.3)
        status, jobs = 0, None
    conn.execute(
        "INSERT OR REPLACE INTO ats_cache (system, token, fetched_at, http_status, body) VALUES (?, ?, ?, ?, ?)",
        (board.system, board.token, now_iso(now), status, json.dumps(jobs) if jobs is not None else None))
    return jobs


def internships(jobs: list[dict] | None) -> list[dict]:
    return [j for j in jobs or [] if is_internship(j["title"])]


def parse_board_response(system: str, data: Any) -> list[dict]:
    """Used by the saved-fixture tests: same parsing as the fetchers, from a raw JSON body."""
    if system == "Greenhouse":
        return [{"title": j["title"], "url": j["absolute_url"]} for j in data["jobs"]]
    if system == "Lever":
        return [{"title": p["text"], "url": p["hostedUrl"]} for p in data]
    if system == "Ashby":
        return [{"title": j["title"], "url": j["jobUrl"]} for j in data["jobs"] if j.get("isListed", True) is not False]
    if system == "Workday":
        return [{"title": p["title"], "url": p.get("externalPath", "")} for p in data["jobPostings"]]
    if system == "Workable":
        return [{"title": j["title"], "url": j.get("url", "")} for j in data["jobs"]]
    if system == "Recruitee":
        return [{"title": o["title"], "url": o.get("careers_url", "")} for o in data["offers"]]
    raise ValueError(system)
