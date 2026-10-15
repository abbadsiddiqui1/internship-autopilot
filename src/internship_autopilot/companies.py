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


def load_successors(path: Path) -> Successors:
    raw = yaml.safe_load(path.read_text())
    return Successors(
        false_matches=raw.get("false_matches") or {},
        successors={k: (v["note"], list(v.get("simplify_names") or [])) for k, v in (raw.get("successors") or {}).items()},
    )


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
        hits = [l for l in by_norm.get(norm(name), []) if l["company_name"] != succ.false_matches.get(name)]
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
