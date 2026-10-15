"""The Today tab (SPEC §6.4): what's new since my last visit and what needs me."""
import json
import sqlite3
from datetime import UTC, date, datetime, timedelta
from typing import Any

from . import applications, roles
from .db import now_iso
from .notify import get_setting, headline, saved_filters, set_setting

LAST_VISIT_KEY = "today.last_visit"
STALE_DAYS = 60  # the list drops roles at 2 months


def digest(conn: sqlite3.Connection, now: datetime | None = None, new_days: int = 3,
           stale_warning_weeks: int = 6) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    last_visit = get_setting(conn, LAST_VISIT_KEY)
    since = datetime.fromisoformat(last_visit) if last_visit else now - timedelta(days=1)
    all_roles = roles.all_roles(conn)
    f = saved_filters(conn)

    new = [r for r in all_roles if r["is_open"] and datetime.fromisoformat(r["first_seen_at"]) > since]
    new.sort(key=lambda r: (r["tier"] != "Easy apply", -r["date_posted"]))
    for r in new:
        r["passes_filters"] = roles.matches(r, f, now, new_days)
    passing = [r for r in new if r["passes_filters"]]

    stale = []
    for r in all_roles:
        age_days = (now.timestamp() - r["date_posted"]) / 86400
        if r["is_open"] and r["priority"] > 0 and not r["application_id"] and age_days >= stale_warning_weeks * 7:
            stale.append({**r, "days_left": max(0, int(STALE_DAYS - age_days))})
    stale.sort(key=lambda r: r["days_left"])

    apps = applications.list_all(conn, now.date() if isinstance(now, datetime) else date.today())
    oa = [a for a in apps if a["oa_days_left"] is not None and 0 <= a["oa_days_left"] <= 7
          and a["status"] not in applications.SIDE_LANE]
    oa.sort(key=lambda a: a["oa_days_left"])
    follow = [a for a in apps if {"Follow up?", "Gone quiet"} & set(a["flags"])]

    problems: list[dict[str, Any]] = []
    last = conn.execute("SELECT * FROM runs WHERE kind = 'sync' AND finished_at IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
    if last and not last["ok"]:
        problems.append({"kind": "sync", "text": json.loads(last["notes"] or "{}").get("error", "Sync failed"),
                         "at": last["finished_at"]})
    elif last:
        for w in json.loads(last["notes"] or "{}").get("warnings", []):
            problems.append({"kind": "sync-warning", "text": w, "at": last["finished_at"]})
    for c in conn.execute("SELECT name, problem, working_link, link_2018, verdict FROM companies "
                          "WHERE problem IS NOT NULL AND problem_reported_at IS NULL ORDER BY verdict = 'BLOCKED' DESC, name"):
        problems.append({"kind": "blocked" if c["verdict"] == "BLOCKED" else "link", "company": c["name"],
                         "text": c["problem"], "link": c["working_link"] or c["link_2018"]})

    watched = {r[0] for r in conn.execute("SELECT name FROM companies WHERE watch = 1")}
    from .companies import norm

    watched_norm = {norm(w) for w in watched}
    for r in new:
        r["watched"] = norm(r["company"]) in watched_norm

    return {
        "since": since.isoformat(timespec="seconds"),
        "first_visit": last_visit is None,
        "headline": headline(len(passing), sum(1 for r in passing if r["tier"] == "Easy apply")),
        "new_roles": new,
        "new_passing_count": len(passing),
        "stale_starred": stale,
        "oa_deadlines": oa,
        "follow_ups": follow,
        "problems": problems,
    }


def mark_seen(conn: sqlite3.Connection, now: datetime | None = None) -> None:
    """Called after the Today tab is shown: the next visit starts from now; link problems were shown once."""
    ts = now_iso(now)
    set_setting(conn, LAST_VISIT_KEY, ts)
    conn.execute("UPDATE companies SET problem_reported_at = ? WHERE problem IS NOT NULL AND problem_reported_at IS NULL",
                 (ts,))
