"""Background prep after each sync (SPEC §15.6): new open roles that pass my saved Roles filters are
prepared ahead of time (Easy apply first, then newest), up to a daily budget, so they're ready to apply.
Without an API key prep still copies the standard fields; nothing here ever submits anything."""
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from . import prep, roles, sessions
from .config import Config
from .db import now_iso
from .notify import saved_filters

DEFAULT_MAX_PER_DAY = 15
Prepare = Callable[[dict[str, Any]], Any]


def settings(cfg: Config) -> dict[str, Any]:
    auto = (cfg.raw.get("prep") or {}).get("auto") or {}
    return {"enabled": bool(auto.get("enabled", True)), "max_per_day": int(auto.get("max_per_day", DEFAULT_MAX_PER_DAY))}


def enqueue_new(conn: sqlite3.Connection, run_id: int, now: datetime | None = None) -> int:
    """Queue this sync's new roles that pass my filters, aren't applied to and have no prep yet."""
    now = now or datetime.now(UTC)
    new_ids = {r[0] for r in conn.execute("SELECT role_id FROM role_events WHERE run_id = ? AND event = 'new'", (run_id,))}
    if not new_ids:
        return 0
    f = saved_filters(conn)
    picked = [r["id"] for r in roles.all_roles(conn)
              if r["id"] in new_ids and r["is_open"] and not r["application_id"] and not r["skipped"]
              and roles.matches(r, f, now)
              and not conn.execute("SELECT 1 FROM prep WHERE role_id = ?", (r["id"],)).fetchone()]
    conn.executemany("INSERT OR IGNORE INTO prep_queue (role_id, queued_at, status) VALUES (?, ?, 'queued')",
                     [(rid, now_iso(now)) for rid in picked])
    return len(picked)


def _local_day(ts: str) -> str:
    return datetime.fromisoformat(ts).astimezone().date().isoformat()


def used_today(conn: sqlite3.Connection, now: datetime | None = None) -> int:
    today = (now or datetime.now(UTC)).astimezone().date().isoformat()
    return sum(1 for r in conn.execute("SELECT finished_at FROM prep_queue WHERE status IN ('done', 'error') "
                                       "AND finished_at IS NOT NULL") if _local_day(r[0]) == today)


def waiting(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Queued roles still open and not applied to, in the order they'll be prepared."""
    queued = {r[0] for r in conn.execute("SELECT role_id FROM prep_queue WHERE status = 'queued'")}
    f, now, jobs = saved_filters(conn), datetime.now(UTC), sessions.applied_jobs(conn)  # my filters may have changed since a role was queued
    rows = [r for r in roles.all_roles(conn) if r["id"] in queued and r["is_open"] and not r["application_id"]
            and roles.matches(r, f, now) and not sessions.same_job_applied(r, jobs)]
    rows.sort(key=lambda r: (r["tier"] != "Easy apply", -r["date_posted"]))
    return rows


def process(cfg: Config, conn: sqlite3.Connection, prepare: Prepare | None = None,
            now: datetime | None = None) -> dict[str, Any]:
    """Prepare queued roles until the day's budget is used; the rest wait for the next run."""
    s = settings(cfg)
    budget_left = max(0, s["max_per_day"] - used_today(conn, now))
    done, errors = [], []
    if not s["enabled"]:
        return {"done": [], "errors": [], **status(cfg, conn, now)}
    prepare = prepare or _default_prepare(cfg, conn)
    for role in waiting(conn):
        if budget_left <= 0:
            break
        try:
            prepare(role)
            conn.execute("UPDATE prep_queue SET status = 'done', finished_at = ?, error = NULL WHERE role_id = ?",
                         (now_iso(now), role["id"]))
            done.append(role["id"])
        except Exception as e:  # noqa: BLE001 - one bad posting mustn't stop the rest; shown in Today
            conn.execute("UPDATE prep_queue SET status = 'error', finished_at = ?, error = ? WHERE role_id = ?",
                         (now_iso(now), f"{type(e).__name__}: {e}"[:300], role["id"]))
            errors.append({"role_id": role["id"], "error": str(e)})
        budget_left -= 1
    return {"done": done, "errors": errors, **status(cfg, conn, now)}


def _default_prepare(cfg: Config, conn: sqlite3.Connection) -> Prepare:
    import asyncio

    from . import llm

    model = llm.ClaudePrep(cfg) if llm.available(cfg) else None
    return lambda role: asyncio.run(prep.prepare(cfg, conn, role, model))


def ready(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Open roles with prep done that pass my saved filters, not applied to or skipped: Easy apply first, newest first."""
    prepped = {r[0] for r in conn.execute("SELECT role_id FROM prep")}
    f, now, jobs = saved_filters(conn), datetime.now(UTC), sessions.applied_jobs(conn)
    rows = [r for r in roles.all_roles(conn)
            if r["id"] in prepped and r["is_open"] and not r["application_id"] and not r["skipped"]
            and roles.matches(r, f, now) and not sessions.same_job_applied(r, jobs)]
    rows.sort(key=lambda r: (r["tier"] != "Easy apply", -r["date_posted"]))
    return rows


def status(cfg: Config, conn: sqlite3.Connection, now: datetime | None = None) -> dict[str, Any]:
    s = settings(cfg)
    used = used_today(conn, now)
    left = waiting(conn)
    return {"ready": len(ready(conn)), "waiting": len(left), "used_today": used, "max_per_day": s["max_per_day"],
            "limit_hit": bool(left) and used >= s["max_per_day"], "enabled": s["enabled"]}


def after_sync(cfg: Config, conn: sqlite3.Connection, run_id: int, prepare: Prepare | None = None) -> dict[str, Any]:
    """Queue this sync's new matching roles and prepare as many as today's budget allows."""
    queued = enqueue_new(conn, run_id)
    return {"queued": queued, **process(cfg, conn, prepare)}
