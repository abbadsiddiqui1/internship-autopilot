"""First-launch import of the Oct 15, 2026 seed files in data/ (SPEC §4.2, §5). The first sync then
replaces the roles with live data, recording the difference as role events."""
import csv
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from .classify import classify
from .config import Config
from .db import now_iso, transaction
from .simplify import SyncError

SEED_DATE = "2026-10-15"
ROLES_JSON = "roles_summer2027.json"
ROLES_CSV = {"Easy apply": "roles_easy_apply.csv", "Everything else": "roles_everything_else.csv"}
COMPANIES_JSON = "easy_application_companies.json"
COMPANIES_CSV = "easy_application_companies.csv"


def _split(value: str, sep: str) -> list[str]:
    return [p.strip() for p in value.split(sep) if p.strip()]


def _ts(day: str) -> int:
    return int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp())


def _csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def has_roles(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT EXISTS (SELECT 1 FROM roles)").fetchone()[0] == 1


def import_seed(cfg: Config, conn: sqlite3.Connection, now: datetime | None = None) -> dict[str, int]:
    seed_dir = cfg.path("seed_dir")
    if has_roles(conn):
        raise SyncError("Roles already in the database; the seed is only for first launch")
    roles = json.loads((seed_dir / ROLES_JSON).read_text(encoding="utf-8"))
    companies = json.loads((seed_dir / COMPANIES_JSON).read_text(encoding="utf-8"))

    # The CSVs and JSON must describe the same data.
    for tier, fname in ROLES_CSV.items():
        csv_ids = {r["id"] for r in _csv(seed_dir / fname)}
        json_ids = {r["id"] for r in roles if r["tier"] == tier}
        if csv_ids != json_ids:
            raise SyncError(f"Seed mismatch: {fname} has {len(csv_ids)} roles, {ROLES_JSON} has {len(json_ids)} {tier}")
    if [c["company"] for c in _csv(seed_dir / COMPANIES_CSV)] != [c["company"] for c in companies]:
        raise SyncError(f"Seed mismatch: {COMPANIES_CSV} and {COMPANIES_JSON} list different companies")
    if len({r["id"] for r in roles}) != len(roles):
        raise SyncError(f"Seed: duplicate role ids in {ROLES_JSON}")

    role_rows = []
    for r in roles:
        system, tier, reason = classify(r["url"], cfg)
        posted = _ts(r["date_posted"])
        role_rows.append({
            "id": r["id"], "company": r["company"], "title": r["title"], "category": r["category"],
            "locations": json.dumps(_split(r["locations"], ";"), ensure_ascii=False),
            "terms": json.dumps(_split(r["terms"], ","), ensure_ascii=False),
            "degrees": json.dumps(_split(r["degrees"], ","), ensure_ascii=False),
            "sponsorship": r["sponsorship"], "url": r["url"], "simplify_url": r["simplify_url"],
            "company_url": r["company_url"], "source": r["source"],
            "date_posted": posted, "date_updated": _ts(r["date_updated"]),
            "system": system, "tier": tier, "tier_reason": reason, "on_easy_list": int(bool(r["on_easy_list"])),
            # Before the app existed, the posting date is the best guess at when a role appeared;
            # this keeps 1,892 seeded roles from all showing as "New".
            "first_seen_at": now_iso(datetime.fromtimestamp(posted, UTC)),
            "last_seen_at": f"{SEED_DATE}T00:00:00+00:00",
        })
    company_rows = [{
        "name": c["company"], "link_2018": c["link_2018"], "location_2018": c["location_2018"],
        "link_status": c["link_status"], "working_link": c["working_link"], "link_note": c["link_note"],
        "checked_by": c["checked_by"], "checked_at": SEED_DATE, "hiring_status": c["hiring_status"],
        "summer2027_open": c["summer2027_open"], "summer2027_easy_apply": c["summer2027_easy_apply"],
        "open_any_term": c["open_any_term"], "best_posting": c["best_current_posting"],
        "best_posting_url": c["best_current_posting_url"], "system_now": c["application_system_now"],
        "successor_note": c["acquired_or_renamed"],
        "successor_summer2027_open": c["successor_summer2027_open"] if c["successor_summer2027_open"] != "" else None,
    } for c in companies]

    started = now_iso(now)
    with transaction(conn):
        conn.executemany(
            """INSERT INTO roles (id, company, title, category, locations, terms, degrees, sponsorship, url,
                 simplify_url, company_url, source, date_posted, date_updated, system, tier, tier_reason,
                 on_easy_list, is_open, first_seen_at, last_seen_at, closed_at)
               VALUES (:id, :company, :title, :category, :locations, :terms, :degrees, :sponsorship, :url,
                 :simplify_url, :company_url, :source, :date_posted, :date_updated, :system, :tier, :tier_reason,
                 :on_easy_list, 1, :first_seen_at, :last_seen_at, NULL)""",
            role_rows,
        )
        conn.executemany(
            """INSERT OR IGNORE INTO companies (name, link_2018, location_2018, link_status, working_link, link_note,
                 checked_by, checked_at, hiring_status, summer2027_open, summer2027_easy_apply, open_any_term,
                 best_posting, best_posting_url, system_now, successor_note, successor_summer2027_open, watch, notes)
               VALUES (:name, :link_2018, :location_2018, :link_status, :working_link, :link_note, :checked_by,
                 :checked_at, :hiring_status, :summer2027_open, :summer2027_easy_apply, :open_any_term,
                 :best_posting, :best_posting_url, :system_now, :successor_note, :successor_summer2027_open, 0, '')""",
            company_rows,
        )
        conn.execute(
            "INSERT INTO runs (kind, started_at, finished_at, computed_count, ok, notes) VALUES ('seed', ?, ?, ?, 1, ?)",
            (started, now_iso(), len(role_rows), json.dumps({"seed_date": SEED_DATE, "companies": len(company_rows)})),
        )
    return {"roles": len(role_rows), "companies": len(company_rows)}
