"""Apply sessions (SPEC §15.6): a list of roles I go through one after another. The app opens each role;
the extension logs my submission; Next role opens the next. Skipping just moves on."""
import json
import sqlite3
from datetime import datetime
from typing import Any

from . import roles
from .db import now_iso, transaction


class SessionError(ValueError):
    pass


def _row(conn: sqlite3.Connection, r: sqlite3.Row | None) -> dict[str, Any] | None:
    if r is None:
        return None
    ids = json.loads(r["role_ids"])
    outcomes = json.loads(r["outcomes"])
    by_id = {x["id"]: x for x in roles.all_roles(conn) if x["id"] in set(ids)}
    items = [{"id": i, "company": by_id[i]["company"], "title": by_id[i]["title"], "url": by_id[i]["url"],
              "tier": by_id[i]["tier"], "outcome": outcomes.get(i)} for i in ids if i in by_id]
    pos = r["position"]
    return {"id": r["id"], "status": r["status"], "position": pos, "total": len(ids), "roles": items,
            "current": items[pos] if r["status"] == "active" and pos < len(items) else None,
            "left": max(0, len(ids) - pos - 1) if r["status"] == "active" else 0,
            "applied": sum(1 for v in outcomes.values() if v == "applied"),
            "skipped": sum(1 for v in outcomes.values() if v == "skipped")}


def current(conn: sqlite3.Connection) -> dict[str, Any] | None:
    return _row(conn, conn.execute("SELECT * FROM apply_sessions WHERE status = 'active' ORDER BY id DESC LIMIT 1").fetchone())


def get(conn: sqlite3.Connection, sid: int) -> dict[str, Any] | None:
    return _row(conn, conn.execute("SELECT * FROM apply_sessions WHERE id = ?", (sid,)).fetchone())


def applied_jobs(conn: sqlite3.Connection) -> set[tuple[str, str]]:
    """(company, title) of everything I applied to: the same job is often listed twice under different links."""
    return {(c.strip().lower(), t.strip().lower()) for c, t in conn.execute("SELECT company, title FROM applications")
            if c and t}


def same_job_applied(role: dict[str, Any], jobs: set[tuple[str, str]]) -> bool:
    return (role["company"].strip().lower(), role["title"].strip().lower()) in jobs


def skipped_before(conn: sqlite3.Connection, besides: int | None = None) -> set[str]:
    """Roles I skipped in an earlier session: later sessions leave them out (Apply on the Roles tab still works)."""
    out: set[str] = set()
    for (o,) in conn.execute("SELECT outcomes FROM apply_sessions WHERE id IS NOT ?", (besides,)):
        out |= {k for k, v in json.loads(o).items() if v == "skipped"}
    return out


def create(conn: sqlite3.Connection, role_ids: list[str], now: datetime | None = None) -> dict[str, Any]:
    """A new session (stopping any active one) over open roles I haven't applied to, in the given order."""
    known = {r["id"]: r for r in roles.all_roles(conn)}
    skipped, jobs = skipped_before(conn), applied_jobs(conn)
    ids = [i for i in dict.fromkeys(role_ids)
           if i in known and known[i]["is_open"] and not known[i]["application_id"] and i not in skipped
           and not same_job_applied(known[i], jobs)]
    if not ids:
        raise SessionError("None of those roles are open, not yet applied to and not skipped in an earlier session")
    with transaction(conn):
        conn.execute("UPDATE apply_sessions SET status = 'stopped', updated_at = ? WHERE status = 'active'", (now_iso(now),))
        sid = conn.execute("INSERT INTO apply_sessions (created_at, updated_at, role_ids, status) VALUES (?, ?, ?, 'active')",
                           (now_iso(now), now_iso(now), json.dumps(ids))).lastrowid
    return get(conn, sid)  # type: ignore[return-value]


def advance(conn: sqlite3.Connection, sid: int, skip: bool = False, now: datetime | None = None) -> dict[str, Any]:
    """Move past the current role (recording applied or skipped) and return the session with its next role."""
    r = conn.execute("SELECT * FROM apply_sessions WHERE id = ?", (sid,)).fetchone()
    if r is None or r["status"] != "active":
        raise SessionError(f"Session {sid} isn't active")
    ids, outcomes, pos = json.loads(r["role_ids"]), json.loads(r["outcomes"]), r["position"]
    cur = ids[pos]
    applied = conn.execute("SELECT 1 FROM applications WHERE role_id = ?", (cur,)).fetchone() is not None
    outcomes[cur] = "skipped" if skip or not applied else "applied"
    # Roles I applied to some other way while the session ran are passed over.
    # So are roles I skipped in an earlier session.
    skipped = skipped_before(conn, besides=sid)
    nxt = pos + 1
    while nxt < len(ids):
        if conn.execute("SELECT 1 FROM applications WHERE role_id = ?", (ids[nxt],)).fetchone():
            outcomes[ids[nxt]] = "applied"
        elif ids[nxt] in skipped:
            outcomes[ids[nxt]] = "skipped"
        else:
            break
        nxt += 1
    status = "active" if nxt < len(ids) else "done"
    conn.execute("UPDATE apply_sessions SET position = ?, outcomes = ?, status = ?, updated_at = ? WHERE id = ?",
                 (min(nxt, len(ids) - 1) if status == "active" else len(ids) - 1, json.dumps(outcomes), status,
                  now_iso(now), sid))
    return get(conn, sid)  # type: ignore[return-value]


def stop(conn: sqlite3.Connection, sid: int, now: datetime | None = None) -> dict[str, Any] | None:
    conn.execute("UPDATE apply_sessions SET status = 'stopped', updated_at = ? WHERE id = ? AND status = 'active'",
                 (now_iso(now), sid))
    return get(conn, sid)


def for_role(conn: sqlite3.Connection, role_id: str) -> dict[str, Any] | None:
    """The active session, if this role is its current one (the side panel then offers Next role)."""
    s = current(conn)
    return s if s and s["current"] and s["current"]["id"] == role_id else None
