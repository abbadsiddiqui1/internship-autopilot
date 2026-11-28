"""Reading roles with my per-role state and application status, plus the Roles tab filters (SPEC §6.1)."""
import json
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

ROLE_SQL = """
SELECT r.*, s.priority, s.notes, s.skipped, s.opened_at, s.resume_variant,
       a.id AS application_id, a.status AS application_status,
       (SELECT json_extract(drafts_json, '$.apply_url') FROM prep WHERE role_id = r.id) AS apply_url
FROM roles r
LEFT JOIN role_state s ON s.role_id = r.id
LEFT JOIN applications a ON a.id = (SELECT MAX(id) FROM applications WHERE role_id = r.id)
"""
BACHELORS = "Bachelor's"

# Where a role is (SPEC §6.1 "US only"). The lists write US places as "City, ST", a state's name, or a
# short form; everything abroad names its country ("London, UK", "Toronto, ON, Canada", "Singapore").
US_STATE_CODES = set("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM "
                     "NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY PR".split())
US_STATE_NAMES = {n.lower() for n in (
    "Alabama", "Alaska", "Arizona", "Arkansas", "California", "Colorado", "Connecticut", "Delaware", "District of Columbia",
    "Florida", "Georgia", "Hawaii", "Idaho", "Illinois", "Indiana", "Iowa", "Kansas", "Kentucky", "Louisiana", "Maine",
    "Maryland", "Massachusetts", "Michigan", "Minnesota", "Mississippi", "Missouri", "Montana", "Nebraska", "Nevada",
    "New Hampshire", "New Jersey", "New Mexico", "New York", "North Carolina", "North Dakota", "Ohio", "Oklahoma",
    "Oregon", "Pennsylvania", "Rhode Island", "South Carolina", "South Dakota", "Tennessee", "Texas", "Utah", "Vermont",
    "Virginia", "Washington", "West Virginia", "Wisconsin", "Wyoming", "Puerto Rico")}
US_SHORT = {"nyc", "sf", "la", "south sf", "bay area", "sf bay area", "dc", "united states", "united states of america",
            "usa", "us", "u.s.", "remote", "remote in usa", "remote in us", "remote in the us", "remote (us)"}


def location_in_us(loc: str) -> bool:
    l = loc.strip().rstrip(".")
    low = l.lower()
    if low in US_SHORT or low in US_STATE_NAMES:
        return True
    if m := re.search(r",\s*([A-Z]{2})$", l):
        return m.group(1) in US_STATE_CODES
    return bool(re.search(r",\s*(usa|united states)$", low))


def in_us(locations: list[str]) -> bool:
    """At least one of the role's locations is in the US. A role with no location listed counts as US
    rather than vanishing from every list."""
    return not locations or any(location_in_us(x) for x in locations)


@dataclass
class Filters:
    tier: str | None = None
    categories: list[str] = field(default_factory=list)
    q: str = ""
    location: str = ""
    remote: bool = False
    us_only: bool = True  # only roles with a US location
    degree: str = "bachelors"  # "bachelors" (open to Bachelor's or none listed) or "any"
    posted_within: int | None = None
    sponsorship: str | None = None  # a sponsorship value, or "not-specified"
    hide_applied: bool = False
    hide_skipped: bool = True
    only_new: bool = False
    view: str = "open"  # "open", "skipped" (only skipped) or "closed" (closed roles I starred or applied to)


def _row(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    for k in ("locations", "terms", "degrees"):
        d[k] = json.loads(d[k] or "[]")
    d["priority"] = d["priority"] or 0
    d["skipped"] = bool(d["skipped"])
    d["on_easy_list"] = bool(d["on_easy_list"])
    d["is_open"] = bool(d["is_open"])
    d["in_us"] = in_us(d["locations"])
    return d


def all_roles(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Open roles, plus closed ones I starred or applied to (for the Closed filter)."""
    rows = conn.execute(ROLE_SQL + " WHERE r.is_open = 1 OR s.priority > 0 OR a.id IS NOT NULL"
                        " ORDER BY r.date_posted DESC, r.company")
    return [_row(r) for r in rows]


def apply_url(conn: sqlite3.Connection, role_id: str) -> str | None:
    """Where Apply opens: the role's link, or the form prep found for a site the extension can't fill."""
    r = get_role(conn, role_id)
    return (r.get("apply_url") or r["url"]) if r else None


def get_role(conn: sqlite3.Connection, role_id: str) -> dict[str, Any] | None:
    r = conn.execute(ROLE_SQL + " WHERE r.id = ?", (role_id,)).fetchone()
    return _row(r) if r else None


def is_new(role: dict[str, Any], now: datetime, new_days: int) -> bool:
    seen = datetime.fromisoformat(role["first_seen_at"])
    return now - seen < timedelta(days=new_days)


def matches(role: dict[str, Any], f: Filters, now: datetime, new_days: int = 3) -> bool:
    if f.view == "closed":
        if role["is_open"]:
            return False
    elif not role["is_open"]:
        return False
    if f.view == "skipped" and not role["skipped"]:
        return False
    if f.view == "open" and f.hide_skipped and role["skipped"]:
        return False
    if f.us_only and not role["in_us"]:
        return False
    if f.tier and role["tier"] != f.tier:
        return False
    if f.categories and role["category"] not in f.categories:
        return False
    if f.q:
        hay = " ".join([role["company"], role["title"], *role["locations"]]).lower()
        if not all(word in hay for word in f.q.lower().split()):
            return False
    if f.location or f.remote:
        locs = [l.lower() for l in role["locations"]]
        loc_ok = bool(f.location) and any(f.location.lower() in l for l in locs)
        remote_ok = f.remote and any("remote" in l for l in locs)
        if not (loc_ok or remote_ok):
            return False
    if f.degree == "bachelors" and role["degrees"] and BACHELORS not in role["degrees"]:
        return False
    if f.posted_within and now.timestamp() - role["date_posted"] > f.posted_within * 86400:
        return False
    if f.sponsorship:
        value = "Other" if f.sponsorship == "not-specified" else f.sponsorship
        if role["sponsorship"] != value:
            return False
    if f.hide_applied and role["application_id"] is not None:
        return False
    if f.only_new and not is_new(role, now, new_days):
        return False
    return True


def filter_roles(roles: list[dict[str, Any]], f: Filters, now: datetime | None = None,
                 new_days: int = 3) -> list[dict[str, Any]]:
    now = now or datetime.now(UTC)
    return [r for r in roles if matches(r, f, now, new_days)]


def set_state(conn: sqlite3.Connection, role_id: str, **changes: Any) -> None:
    allowed = {k: v for k, v in changes.items() if k in ("priority", "notes", "skipped", "opened_at", "resume_variant")}
    if "priority" in allowed and allowed["priority"] is not None and not 0 <= int(allowed["priority"]) <= 3:
        raise ValueError("priority must be 0-3")
    if "skipped" in allowed:
        allowed["skipped"] = int(bool(allowed["skipped"]))
    if not allowed:
        return
    conn.execute("INSERT INTO role_state (role_id) VALUES (?) ON CONFLICT (role_id) DO NOTHING", (role_id,))
    conn.execute(f"UPDATE role_state SET {', '.join(f'{k} = ?' for k in allowed)} WHERE role_id = ?",
                 [*allowed.values(), role_id])
