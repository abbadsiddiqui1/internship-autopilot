"""Refresh the easy-application companies' hiring counts from Simplify data on every sync.
Ported from reference/easy_xref.py; link fields belong to `intern verify-easy` and aren't touched."""
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .simplify import Listing

SUFFIX = re.compile(
    r"\b(inc|llc|ltd|corp|corporation|co|company|technologies|technology|labs|lab|hq|software|systems|group"
    r"|the|io|ai|app)\b")


@dataclass(frozen=True)
class Successors:
    false_matches: dict[str, str]
    successors: dict[str, tuple[str, list[str]]]  # name -> (note, Simplify names)
    careers: dict[str, str]  # name -> successor's careers page


def load_successors(path: Path) -> Successors:
    raw = yaml.safe_load(path.read_text())
    entries = raw.get("successors") or {}
    return Successors(
        false_matches=raw.get("false_matches") or {},
        successors={k: (v["note"], list(v.get("simplify_names") or [])) for k, v in entries.items()},
        careers={k: v["careers_url"] for k, v in entries.items() if v.get("careers_url")},
    )


def direct_hits(name: str, by_norm: dict[str, list[Listing]], succ: Successors) -> list[Listing]:
    """Simplify listings for an easy-application company (name match minus known false matches)."""
    return [l for l in by_norm.get(norm(name), []) if l["company_name"] != succ.false_matches.get(name)]


def index_by_norm(listings: list[Listing]) -> dict[str, list[Listing]]:
    out: dict[str, list[Listing]] = {}
    for l in listings:
        if l["is_visible"]:
            out.setdefault(norm(l["company_name"]), []).append(l)
    return out


def norm(name: str) -> str:
    n = name.lower().replace("&", "and")
    n = re.sub(r"\(.*?\)", " ", n)
    n = re.sub(r"[^a-z0-9 ]", " ", n)
    n = SUFFIX.sub(" ", n)
    return re.sub(r"\s+", "", n)


def refresh(conn: sqlite3.Connection, listings: list[Listing], open_ids: set[str],
            classify: Callable[[str], tuple[str, str, str]], succ: Successors) -> set[str]:
    """Update hiring columns for every company. `classify(url)` -> (system, tier, reason).
    Returns the open role ids that belong to a company on the list (directly, not via a successor)."""
    by_name: dict[str, list[Listing]] = {}
    for l in listings:
        if l["is_visible"]:
            by_name.setdefault(l["company_name"], []).append(l)
    by_norm: dict[str, list[Listing]] = {}
    for name, ls in by_name.items():
        by_norm.setdefault(norm(name), []).extend(ls)

    on_list: set[str] = set()
    rows = []
    for (name,) in conn.execute("SELECT name FROM companies ORDER BY name"):
        hits = direct_hits(name, by_norm, succ)
        open_hits = [l for l in hits if l["id"] in open_ids]
        active_hits = [l for l in hits if l["active"]]
        on_list.update(l["id"] for l in open_hits)

        note, succ_names = succ.successors.get(name, ("", []))
        succ_open = [l for n in succ_names for l in by_name.get(n, []) if l["id"] in open_ids]

        if open_hits:
            status = "Hiring - Summer 2027 open"
        elif active_hits:
            status = "Hiring - other term open"
        elif hits:
            status = "Interned recently - nothing open"
        elif note and succ_open:
            status = "Acquired/renamed - successor hiring Summer 2027"
        elif note and not succ_names and any(w in note for w in ("Shut down", "Liquidated")):
            status = "Defunct"
        elif note:
            status = "Acquired/renamed"
        else:
            status = "No internship postings found"

        pool = open_hits or active_hits or hits
        best = max(pool, key=lambda l: l["date_posted"]) if pool else None
        systems = sorted({classify(l["url"])[0] for l in hits})
        rows.append({
            "name": name,
            "hiring_status": status,
            "summer2027_open": len(open_hits),
            "summer2027_easy_apply": sum(1 for l in open_hits if classify(l["url"])[1] == "Easy apply"),
            "open_any_term": len(active_hits),
            "best_posting": best["title"] if best else "",
            "best_posting_url": best["url"] if best else "",
            "system_now": ", ".join(systems),
            "successor_note": note,
            "successor_summer2027_open": len(succ_open) if succ_names else None,
        })
    conn.executemany(
        """UPDATE companies SET hiring_status = :hiring_status, summer2027_open = :summer2027_open,
             summer2027_easy_apply = :summer2027_easy_apply, open_any_term = :open_any_term,
             best_posting = :best_posting, best_posting_url = :best_posting_url, system_now = :system_now,
             successor_note = :successor_note, successor_summer2027_open = :successor_summer2027_open
           WHERE name = :name""",
        rows,
    )
    return on_list


def summary(conn: sqlite3.Connection) -> dict[str, Any]:
    return dict(conn.execute("SELECT hiring_status, COUNT(*) FROM companies GROUP BY 1 ORDER BY 2 DESC").fetchall())


# --- Companies tab (SPEC §6.3) ------------------------------------------------------------------

GROUPS = ("Hiring interns now", "Acquired or renamed", "Careers page, no internships listed",
          "No careers page found", "Company gone")


def group_of(co: dict[str, Any]) -> str:
    if (co["summer2027_open"] or 0) > 0 or (co["ats_interns_open"] or 0) > 0:
        return GROUPS[0]
    if co["successor_note"] or co["link_status"] in ("Acquired or renamed - new link", "Acquired - no careers link found"):
        return GROUPS[1]
    if co["link_status"] == "Company gone":
        return GROUPS[4]
    if co["link_status"] == "Site up, no careers page" or not co["working_link"]:
        return GROUPS[3]
    return GROUPS[2]


def list_for_tab(conn: sqlite3.Connection, easy_systems: set[str], succ: Successors) -> list[dict[str, Any]]:
    import json

    out = []
    for r in conn.execute("SELECT * FROM companies"):
        co = dict(r)
        systems = [s.strip() for s in (co["system_now"] or "").split(",") if s.strip()]
        if not systems and co["ats_system"]:
            systems = [co["ats_system"]]
        co["systems"] = systems
        co["is_easy"] = bool(systems) and any(s in easy_systems for s in systems)
        co["still_easy"] = ("Yes" if systems and all(s in easy_systems for s in systems)
                            else "Partly" if co["is_easy"] else "No" if systems else "")
        co["group"] = group_of(co)
        co["watch"] = bool(co["watch"])
        co["ats_intern_titles"] = json.loads(co["ats_intern_titles"] or "[]")
        co["successor_names"] = succ.successors.get(co["name"], ("", []))[1]
        co["blocked"] = co["verdict"] == "BLOCKED"
        co["checked_by_hand"] = co["checked_by"] == MANUAL
        out.append(co)
    order = {g: i for i, g in enumerate(GROUPS)}
    out.sort(key=lambda c: (order[c["group"]], not c["is_easy"], -(c["summer2027_open"] or 0), c["name"].lower()))
    return out


MANUAL = "Checked by hand"


def record_manual_check(conn: sqlite3.Connection, name: str, result: str, new_link: str | None, now: str) -> bool:
    """My own check of a site that blocks automated checks (the one case verify-easy leaves to me)."""
    co = conn.execute("SELECT * FROM companies WHERE name = ?", (name,)).fetchone()
    if co is None:
        return False
    link = (new_link or "").strip() or None
    if link and not link.startswith(("http://", "https://")):
        raise ValueError("The new link must start with http:// or https://")
    acquired = co["link_status"] in ("Acquired or renamed - new link", "Acquired - no careers link found")
    if result == "works":
        link = link or co["working_link"] or co["link_2018"]
        status = "Works" if link == co["link_2018"] else ("Acquired or renamed - new link" if acquired else "Moved - new link")
        verdict, note = "MANUAL_OK", "Opened by hand: the careers page works."
    elif result == "broken":
        if link:
            status = "Acquired or renamed - new link" if acquired else "Moved - new link"
            note = "Opened by hand: the old page is broken; using the link I found."
        else:
            status, note = "Site up, no careers page", "Opened by hand: no working careers page."
        verdict = "MANUAL_BROKEN"
        link = link or ""
    else:
        raise ValueError("result must be 'works' or 'broken'")
    conn.execute(
        """UPDATE companies SET link_status = ?, working_link = ?, verdict = ?, checked_by = ?, checked_at = ?,
             link_note = ?, problem = NULL, problem_reported_at = NULL WHERE name = ?""",
        (status, link, verdict, MANUAL, now, note, name))
    return True


def update_company(conn: sqlite3.Connection, name: str, watch: bool | None = None, notes: str | None = None) -> bool:
    sets, args = [], []
    if watch is not None:
        sets.append("watch = ?")
        args.append(int(watch))
    if notes is not None:
        sets.append("notes = ?")
        args.append(notes)
    if not sets:
        return True
    cur = conn.execute(f"UPDATE companies SET {', '.join(sets)} WHERE name = ?", [*args, name])
    return cur.rowcount == 1
