"""Read my Simplify tracker page (sent by the extension while I have it open) and mark those roles Applied.

Simplify keeps its own record of what I applied to. The extension reads the tracker's text in my own browser,
never signs in or clicks anything; this matches its rows to roles by company and title (the roles come from
Simplify's list, so the names are spelled the same)."""
import json
import re
import sqlite3
from datetime import datetime
from typing import Any

from . import ext
from .config import Config

WINDOW = 2  # lines on each side of a title that belong to the same tracker row
APPLIED_WORDS = re.compile(r"\b(applied|interview\w*|screen\w*|offer\w*|reject\w*|assessment|oa)\b", re.I)
SAVED_ONLY = re.compile(r"\b(saved|bookmarked|not applied)\b", re.I)
SECTION = re.compile(r"^(saved|bookmarked|not applied|applied|interview\w*|screen\w*|offers?|rejected|archived)( \d+)?$")


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def match(conn: sqlite3.Connection, text: str) -> list[dict[str, Any]]:
    """Roles the tracker text lists as applied to (or further along) that the app has no application for."""
    lines = [norm(x) for x in text.splitlines()]
    lines = [x for x in lines if x]
    by_title: dict[str, list[sqlite3.Row]] = {}
    for r in conn.execute("SELECT r.id, r.company, r.title FROM roles r WHERE NOT EXISTS "
                          "(SELECT 1 FROM applications a WHERE a.role_id = r.id)"):
        by_title.setdefault(norm(r["title"]), []).append(r)
    found: dict[str, dict[str, Any]] = {}
    section = ""
    for i, line in enumerate(lines):
        if SECTION.match(line):
            section = line  # a column or tab heading such as "Saved (3)"
            continue
        if SAVED_ONLY.match(section):
            continue
        for r in by_title.get(line, []):
            window = " | ".join(lines[max(0, i - WINDOW): i + WINDOW + 1])
            if f" {norm(r['company'])} " not in f" {window.replace(' | ', ' ')} ":
                continue
            if not APPLIED_WORDS.search(window):
                continue  # a job I only saved there, or one Simplify just lists
            found[r["id"]] = {"id": r["id"], "company": r["company"], "title": r["title"]}
    return list(found.values())


# Simplify's own job data (JSON the tracker page downloads): any object naming a company and a job title, or
# carrying a job link, with a status. Key names vary, so look them up loosely.
TITLE_KEYS = ("title", "job_title", "jobtitle", "position", "position_title", "role", "role_title", "name")
COMPANY_KEYS = ("company", "company_name", "companyname", "employer", "organization", "org")
STATUS_KEYS = ("status", "application_status", "applicationstatus", "stage", "state", "tracker_status", "column")
SAVED_STATUS = re.compile(r"^(saved|bookmarked?|not[ _-]?applied|interested|wishlist|todo|to[ _-]?apply|archived?)$", re.I)
# Whole words only: "accepting_applications" on a listing is not "applied".
APPLIED_STATUS = re.compile(r"\b(applied|interview\w*|screen(ing)?|offer(ed)?|rejected|assessment|oa|onsite|phone|"
                            r"final|accepted|declined|ghosted|withdrawn|hired|submitted)\b", re.I)
URL_RE = re.compile(r"https?://[^\s\"'<>]+")


def _text(v: Any) -> str:
    if isinstance(v, str):
        return v
    if isinstance(v, dict):
        for k in ("name", "title", "label", "value"):
            if isinstance(v.get(k), str):
                return v[k]
    return ""


def _get(d: dict[str, Any], keys: tuple[str, ...]) -> str:
    low = {re.sub(r"[^a-z_]", "", k.lower()): v for k, v in d.items()}
    for k in keys:
        if k in low and (t := _text(low[k])):
            return t
    return ""


def _status(d: dict[str, Any], inherited: str) -> str:
    return _get(d, STATUS_KEYS) or inherited


def json_rows(data: Any, status: str = "", out: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Every job-like object: {company, title, urls, status}. A status on an enclosing object (a tracker column)
    carries down to the jobs inside it."""
    out = [] if out is None else out
    if isinstance(data, list):
        for x in data:
            json_rows(x, status, out)
    elif isinstance(data, dict):
        st = _status(data, status)
        company, title = _get(data, COMPANY_KEYS), _get(data, TITLE_KEYS)
        urls = URL_RE.findall(" ".join(str(v) for v in data.values() if isinstance(v, str)))
        if company and title or urls:
            out.append({"company": company, "title": title, "urls": urls, "status": st})
        for v in data.values():
            if isinstance(v, (dict, list)):
                json_rows(v, st, out)
    return out


def match_json(conn: sqlite3.Connection, data: Any) -> list[dict[str, Any]]:
    unapplied = [dict(r) for r in conn.execute("SELECT r.id, r.company, r.title, r.url FROM roles r WHERE NOT EXISTS "
                                               "(SELECT 1 FROM applications a WHERE a.role_id = r.id)")]
    by_name = {}
    for r in unapplied:
        by_name.setdefault((norm(r["company"]), norm(r["title"])), []).append(r)
    by_id: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for r in unapplied:
        for i in ext.ats_ids(r["url"]):
            by_id.setdefault(i, []).append(r)
    # Simplify's tracker: each job's link is simplify.jobs/jobs/click/<id>, and <id> is the role's own id
    # (the roles come from Simplify's list). Status 2 and up is Applied or further; 1 is only Saved.
    found: dict[str, dict[str, Any]] = {}
    known = {r["id"] for r in unapplied}
    for item in (data.get("items") or []) if isinstance(data, dict) else []:
        m = re.search(r"/click/([0-9a-f-]{36})", str(item.get("job_posting_url") or ""))
        statuses = [e.get("status") for e in item.get("status_events") or [] if isinstance(e, dict)]
        if m and m.group(1) in known and any(isinstance(x, int) and x >= 2 for x in statuses):
            r = next(r for r in unapplied if r["id"] == m.group(1))
            found[r["id"]] = {"id": r["id"], "company": r["company"], "title": r["title"]}
    for row in json_rows(data):
        st = re.sub(r"[_-]+", " ", row["status"]).strip()
        if not st or SAVED_STATUS.match(st) or not APPLIED_STATUS.search(st):
            continue  # only jobs Simplify says I applied to (or got further with)
        hits = by_name.get((norm(row["company"]), norm(row["title"])), [])
        for u in row["urls"]:
            for i in ext.ats_ids(u):
                hits = hits + by_id.get(i, [])
        for r in hits:
            found[r["id"]] = {"id": r["id"], "company": r["company"], "title": r["title"]}
    return list(found.values())


def import_tracker(cfg: Config, conn: sqlite3.Connection, url: str, text: str = "", json_body: str = "",
                   source_url: str = "", now: datetime | None = None) -> dict[str, Any]:
    """Mark Applied what my Simplify pages show I applied to. Copies stay in logs/captures/simplify/
    (gitignored) so the matching can be checked against what Simplify really sends."""
    out = cfg.path("logs_dir") / "captures" / "simplify"
    out.mkdir(parents=True, exist_ok=True)
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S-%f")
    marked: list[dict[str, Any]] = []
    if json_body:
        (out / f"{stamp}.json").write_text(f"// {source_url} on {url}\n{json_body}")
        try:
            marked = match_json(conn, json.loads(json_body))
        except ValueError:
            marked = []
    elif text and re.search(r"track|appl", url, re.I):  # my tracker's text; other pages only list jobs
        (out / f"{stamp}.txt").write_text(f"# {url}\n{text}")
        marked = match(conn, text)
    for m in marked:
        ext.record_submitted(cfg, conn, m["id"], [], "Simplify lists it as applied", now=now)
    _trim(out)
    return {"marked": marked}


def _trim(folder: Any, keep: int = 300) -> None:
    files = sorted(folder.iterdir(), key=lambda f: f.stat().st_mtime)
    for f in files[:-keep]:
        f.unlink(missing_ok=True)
