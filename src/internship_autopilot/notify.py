"""macOS notifications (SPEC §6.4, §9.1): after a sync, if new roles pass my saved Roles filters or a
watched company posted a Summer 2027 role; and whenever a sync stops with an error."""
import json
import sqlite3
import subprocess
from datetime import UTC, datetime
from typing import Any

from . import roles
from .config import Config

FILTERS_KEY = "roles.filters"


def get_setting(conn: sqlite3.Connection, key: str) -> Any:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return json.loads(row["value"]) if row else None


def set_setting(conn: sqlite3.Connection, key: str, value: Any) -> None:
    conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                 (key, json.dumps(value)))


def saved_filters(conn: sqlite3.Connection) -> roles.Filters:
    """The Roles tab's filters as I last left them (saved by the app); search text isn't a standing filter."""
    f = get_setting(conn, FILTERS_KEY) or {}
    return roles.Filters(
        categories=f.get("categories", []), location=f.get("location", ""), remote=bool(f.get("remote")),
        us_only=bool(f.get("usOnly", True)),
        degree=f.get("degree", "bachelors"), sponsorship=f.get("sponsorship") or None,
        hide_applied=bool(f.get("hideApplied")), hide_skipped=bool(f.get("hideSkipped", True)))


def notify(cfg: Config, title: str, message: str, subtitle: str = "") -> None:
    cmd = cfg.raw.get("notify_command")
    if cmd:  # tests and the Playwright server swap osascript for a no-op
        subprocess.run([*cmd, title, message, subtitle], check=False)
        return
    def q(s: str) -> str:
        return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
    script = f"display notification {q(message)} with title {q(title)}" + (f" subtitle {q(subtitle)}" if subtitle else "")
    subprocess.run(["osascript", "-e", script], check=False, capture_output=True)


def new_role_summary(conn: sqlite3.Connection, run_id: int) -> dict[str, Any]:
    new_ids = {r[0] for r in conn.execute("SELECT role_id FROM role_events WHERE run_id = ? AND event = 'new'", (run_id,))}
    if not new_ids:
        return {"total": 0, "easy": 0, "watched": []}
    f = saved_filters(conn)
    now = datetime.now(UTC)
    passing = [r for r in roles.all_roles(conn) if r["id"] in new_ids and roles.matches(r, f, now)]
    watched = {r[0] for r in conn.execute("SELECT name FROM companies WHERE watch = 1")}
    from .companies import norm

    watched_norm = {norm(w): w for w in watched}
    hits = sorted({watched_norm[norm(r["company"])] for r in roles.all_roles(conn)
                   if r["id"] in new_ids and norm(r["company"]) in watched_norm})
    return {"total": len(passing), "easy": sum(1 for r in passing if r["tier"] == "Easy apply"), "watched": hits}


def headline(total: int, easy: int) -> str:
    return f"{total} new role{'s' if total != 1 else ''}, {easy} Easy apply"


def after_sync(cfg: Config, conn: sqlite3.Connection, result: Any, prepped: dict[str, Any] | None = None) -> dict[str, Any] | None:
    s = new_role_summary(conn, result.run_id)
    if s["total"] == 0 and not s["watched"] and not (prepped and prepped.get("done")):
        return None
    message = headline(s["total"], s["easy"])
    if prepped and prepped.get("ready"):
        message += f" · {prepped['ready']} ready to apply"
    if prepped and prepped.get("limit_hit"):
        message += f" ({prepped['waiting']} more wait for tomorrow's prep budget)"
    subtitle = f"Watched: {', '.join(s['watched'])} posted Summer 2027 roles" if s["watched"] else ""
    notify(cfg, "Internship Autopilot", message, subtitle)
    return {**s, "message": message}


def sync_failed(cfg: Config, error: str) -> None:
    notify(cfg, "Internship Autopilot: sync stopped", error.splitlines()[0][:200])
