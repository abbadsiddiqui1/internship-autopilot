"""Applications I've submitted: statuses, history, auto-flags and stats (SPEC §6.2, §6.6)."""
import sqlite3
from datetime import date, datetime, timedelta
from typing import Any

from .db import now_iso, transaction

STAGES = ("Applied", "OA", "Recruiter screen", "Interview", "Final round", "Offer")
SIDE_LANE = ("Rejected", "Withdrawn", "No response")
STATUSES = STAGES + SIDE_LANE
ACTIVE = STAGES[:-1]  # still waiting on the company

FIELDS = ("role_id", "company", "title", "url", "tier", "date_applied", "status", "status_date", "resume_version",
          "cover_letter", "referral", "oa_deadline", "next_step", "next_step_date", "contact", "notes")

FOLLOW_UP_DAYS = 21
GONE_QUIET_DAYS = 30
OA_SOON_DAYS = 3


class ApplicationError(ValueError):
    pass


def _day(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def flags(app: dict[str, Any], today: date) -> list[str]:
    out = []
    since = _day(app["status_date"]) or _day(app["date_applied"])
    days_in_status = (today - since).days if since else 0
    if app["status"] in ACTIVE and days_in_status >= GONE_QUIET_DAYS:
        out.append("Gone quiet")
    elif app["status"] == "Applied" and days_in_status >= FOLLOW_UP_DAYS:
        out.append("Follow up?")
    oa = _day(app["oa_deadline"])
    if oa and app["status"] not in SIDE_LANE and 0 <= (oa - today).days <= OA_SOON_DAYS:
        out.append("OA due soon")
    return out


def _clean(data: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in data.items() if k in FIELDS}
    if "status" in out and out["status"] not in STATUSES:
        raise ApplicationError(f"Unknown status {out['status']!r}; use one of {', '.join(STATUSES)}")
    if "cover_letter" in out and out["cover_letter"] is not None:
        out["cover_letter"] = int(bool(out["cover_letter"]))
    for k in ("date_applied", "status_date", "oa_deadline", "next_step_date"):
        if out.get(k) and _day(out[k]) is None:
            raise ApplicationError(f"{k} must be a date like 2026-10-15")
    return out


def get(conn: sqlite3.Connection, app_id: int, today: date | None = None) -> dict[str, Any] | None:
    rows = list_all(conn, today, app_id=app_id)
    return rows[0] if rows else None


def list_all(conn: sqlite3.Connection, today: date | None = None, app_id: int | None = None) -> list[dict[str, Any]]:
    today = today or date.today()
    where, args = ("WHERE a.id = ?", (app_id,)) if app_id is not None else ("", ())
    apps = [dict(r) for r in conn.execute(
        f"""SELECT a.*, r.system, r.is_open AS role_is_open FROM applications a
            LEFT JOIN roles r ON r.id = a.role_id {where} ORDER BY a.date_applied DESC, a.id DESC""", args)]
    events: dict[int, list[dict[str, Any]]] = {}
    ev_where = "WHERE application_id = ?" if app_id is not None else ""
    for e in conn.execute(f"SELECT * FROM application_events {ev_where} ORDER BY at, id", args):
        events.setdefault(e["application_id"], []).append(dict(e))
    for a in apps:
        a["history"] = events.get(a["id"], [])
        a["flags"] = flags(a, today)
        applied = _day(a["date_applied"])
        a["days_since_applied"] = (today - applied).days if applied else None
        oa = _day(a["oa_deadline"])
        a["oa_days_left"] = (oa - today).days if oa else None
        a["is_easy"] = a["tier"] == "Easy apply"
    return apps


def create(conn: sqlite3.Connection, data: dict[str, Any], now: datetime | None = None,
           resume_version: str | None = None, resume_picker: Any = None) -> dict[str, Any]:
    """resume_picker(role) -> label of the resume sent for that role (records resume_version)."""
    _default_resume = resume_picker or (lambda _c: None)
    data = _clean(data)
    today = (now.date() if now else date.today()).isoformat()
    if role_id := data.get("role_id"):
        role = conn.execute("SELECT r.company, r.title, r.url, r.tier, r.category, s.resume_variant FROM roles r "
                            "LEFT JOIN role_state s ON s.role_id = r.id WHERE r.id = ?", (role_id,)).fetchone()
        if role is None:
            raise ApplicationError(f"No role {role_id}")
        existing = conn.execute("SELECT id FROM applications WHERE role_id = ?", (role_id,)).fetchone()
        if existing:
            return get(conn, existing["id"])  # one application per role
        role_data = dict(role)
        picked_for = dict(role_data)
        role_data.pop("category"), role_data.pop("resume_variant")
        data = {**role_data, **{k: v for k, v in data.items() if v not in (None, "")}}
        if resume_version is None and "resume_version" not in data:
            resume_version = _default_resume(picked_for)
        if resume_version:
            data.setdefault("resume_version", resume_version)
    elif not (data.get("company") and data.get("title")):
        raise ApplicationError("An application needs a role, or a company and a role title")
    data.setdefault("tier", None)
    data.setdefault("date_applied", today)
    data.setdefault("status", "Applied")
    data.setdefault("status_date", data["date_applied"])
    cols = list(data)
    with transaction(conn):
        app_id = conn.execute(
            f"INSERT INTO applications ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
            [data[c] for c in cols]).lastrowid
        conn.execute("INSERT INTO application_events (application_id, from_status, to_status, at, note) "
                     "VALUES (?, NULL, ?, ?, 'Created')", (app_id, data["status"], now_iso(now)))
    return get(conn, app_id)


def update(conn: sqlite3.Connection, app_id: int, data: dict[str, Any], now: datetime | None = None,
           note: str | None = None) -> dict[str, Any]:
    data = _clean(data)
    current = conn.execute("SELECT status FROM applications WHERE id = ?", (app_id,)).fetchone()
    if current is None:
        raise ApplicationError(f"No application {app_id}")
    changed_status = "status" in data and data["status"] != current["status"]
    if changed_status and "status_date" not in data:
        data["status_date"] = (now.date() if now else date.today()).isoformat()
    with transaction(conn):
        if data:
            conn.execute(f"UPDATE applications SET {', '.join(f'{k} = ?' for k in data)} WHERE id = ?",
                         [*data.values(), app_id])
        if changed_status:
            conn.execute("INSERT INTO application_events (application_id, from_status, to_status, at, note) "
                         "VALUES (?, ?, ?, ?, ?)", (app_id, current["status"], data["status"], now_iso(now), note))
    return get(conn, app_id)


def delete(conn: sqlite3.Connection, app_id: int) -> None:
    with transaction(conn):
        conn.execute("DELETE FROM application_events WHERE application_id = ?", (app_id,))
        conn.execute("DELETE FROM applications WHERE id = ?", (app_id,))


def stats(conn: sqlite3.Connection, today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    apps = list_all(conn, today)
    week_start = today - timedelta(days=today.weekday())
    responded = [a for a in apps if a["status"] not in ("Applied", "No response")]
    return {
        "total": len(apps),
        "applied_this_week": sum(1 for a in apps if (_day(a["date_applied"]) or date.min) >= week_start),
        "response_rate": round(len(responded) / len(apps), 3) if apps else None,
        "by_stage": {s: sum(1 for a in apps if a["status"] == s) for s in STATUSES},
        "easy": sum(1 for a in apps if a["tier"] == "Easy apply"),
        "other": sum(1 for a in apps if a["tier"] != "Easy apply"),
    }
