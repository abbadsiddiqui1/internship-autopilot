"""`intern sync` (SPEC §9.1): fast-forward -> load + validate -> filter -> classify -> upsert roles ->
role events -> company hiring counts -> runs row. Any SyncError stops it with nothing written but
a failed runs row."""
import fcntl
import json
import sqlite3
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import cache
from typing import Any

from . import companies, simplify
from .classify import classify, extra_work_roles
from .config import Config
from .db import now_iso, transaction
from .seed import ROLES_JSON, has_roles, import_seed
from .simplify import Listing, Rules, SyncError

# Upstream fields whose change is reported as a `changed` event (dates change too often to matter).
TRACKED = ("company", "title", "category", "locations", "terms", "degrees", "sponsorship", "url", "company_url")
ROLE_COLUMNS = (
    "id", "company", "title", "category", "locations", "terms", "degrees", "sponsorship", "url", "simplify_url",
    "company_url", "source", "date_posted", "date_updated", "system", "tier", "tier_reason", "on_easy_list",
)


@dataclass
class SyncResult:
    run_id: int
    upstream_sha: str
    upstream_time: datetime
    check: simplify.SelfCheck
    computed_count: int
    by_system: Counter[tuple[str, str]]
    events: Counter[str]
    seeded: dict[str, int] | None = None
    company_status: dict[str, Any] = field(default_factory=dict)


@contextmanager
def _lock(cfg: Config) -> Iterator[None]:
    path = cfg.path("database").with_suffix(".lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as e:
            raise SyncError("Another sync is already running") from e
        yield


def role_record(l: Listing, rules: Rules, cls: Callable[[str], tuple[str, str, str]], on_list: set[str]) -> dict:
    system, tier, reason = cls(l["url"])
    return {
        "id": l["id"],
        "company": l["company_name"].strip(),
        "title": l["title"].strip(),
        "category": simplify.category_of(l, rules),
        "locations": json.dumps(l["locations"], ensure_ascii=False),
        "terms": json.dumps(l["terms"], ensure_ascii=False),
        "degrees": json.dumps(l["degrees"], ensure_ascii=False),
        "sponsorship": l["sponsorship"],
        "url": l["url"],
        "simplify_url": f"https://simplify.jobs/p/{l['id']}" if l["source"] == "Simplify" else "",
        "company_url": l["company_url"],
        "source": l["source"],
        "date_posted": l["date_posted"],
        "date_updated": l["date_updated"],
        "system": system,
        "tier": tier,
        "tier_reason": reason,
        "on_easy_list": int(l["id"] in on_list),
    }


def apply_listings(conn: sqlite3.Connection, run_id: int, listings: list[Listing], open_now: list[Listing],
                   on_list: set[str], rules: Rules, cls: Callable[[str], tuple[str, str, str]],
                   now: datetime) -> Counter[str]:
    """Upsert open roles, close the ones that left, and write role_events. Call inside a transaction."""
    ts = now_iso(now)
    existing = {r["id"]: r for r in conn.execute("SELECT * FROM roles")}
    events: list[tuple[int, str, str, str | None, str]] = []
    cols = ", ".join(ROLE_COLUMNS)
    params = ", ".join(f":{c}" for c in ROLE_COLUMNS)
    sets = ", ".join(f"{c} = :{c}" for c in ROLE_COLUMNS if c != "id")

    extra = extra_work_roles(conn)
    for l in open_now:
        rec = role_record(l, rules, cls, on_list)
        if rec["id"] in extra:
            rec |= {"tier": "Everything else", "tier_reason": extra[rec["id"]]}
        old = existing.get(rec["id"])
        if old is None:
            conn.execute(
                f"INSERT INTO roles ({cols}, is_open, first_seen_at, last_seen_at) VALUES ({params}, 1, :ts, :ts)",
                {**rec, "ts": ts})
            events.append((run_id, rec["id"], "new", None, ts))
            continue
        if not old["is_open"]:
            events.append((run_id, rec["id"], "reopened", None, ts))
        elif changes := {f: [old[f], rec[f]] for f in TRACKED if old[f] != rec[f]}:
            events.append((run_id, rec["id"], "changed", json.dumps(changes, ensure_ascii=False), ts))
        conn.execute(f"UPDATE roles SET {sets}, is_open = 1, last_seen_at = :ts, closed_at = NULL WHERE id = :id",
                     {**rec, "ts": ts})

    open_ids = {l["id"] for l in open_now}
    by_id = {l["id"]: l for l in listings}
    for rid, old in existing.items():
        if old["is_open"] and rid not in open_ids:
            conn.execute("UPDATE roles SET is_open = 0, closed_at = ? WHERE id = ?", (ts, rid))
            reason = simplify.close_reason(by_id.get(rid), rules, now)
            events.append((run_id, rid, "closed", json.dumps({"reason": reason}), ts))

    conn.executemany("INSERT INTO role_events (run_id, role_id, event, detail, at) VALUES (?, ?, ?, ?, ?)", events)
    return Counter(e[2] for e in events)


Progress = Callable[[str], None]


def run_sync(cfg: Config, conn: sqlite3.Connection, *, fetch: bool = True, now: datetime | None = None,
             progress: Progress | None = None) -> SyncResult:
    now = now or datetime.now(UTC)
    run_id = conn.execute("INSERT INTO runs (kind, started_at, ok) VALUES ('sync', ?, 0)", (now_iso(),)).lastrowid
    assert run_id is not None
    try:
        with _lock(cfg):
            return _sync(cfg, conn, run_id, fetch, now, progress or (lambda _: None))
    except Exception as e:
        msg = str(e) if isinstance(e, SyncError) else f"Unexpected {type(e).__name__}: {e}"
        conn.execute("UPDATE runs SET finished_at = ?, ok = 0, notes = ? WHERE id = ?",
                     (now_iso(), json.dumps({"error": msg}), run_id))
        raise


def _sync(cfg: Config, conn: sqlite3.Connection, run_id: int, fetch: bool, now: datetime,
          progress: Progress) -> SyncResult:
    repo = cfg.path("simplify_repo")
    if fetch:
        progress("Fetching upstream")
        simplify.fast_forward(repo, cfg.raw["simplify_branch"])
    progress("Validating listings.json")
    sha, upstream_time = simplify.head(repo)
    listings = simplify.load_listings(repo)
    rules = simplify.read_rules(repo, cfg.raw.get("simplify_timezone", simplify.DEFAULT_TZ))
    simplify.check_categories(listings, rules)
    check = simplify.self_check(repo, rules, sha, listings, now)
    open_now = simplify.open_listings(listings, rules, now)
    progress("Updating roles")

    seeded = None
    if not has_roles(conn) and (cfg.path("seed_dir") / ROLES_JSON).exists():
        seeded = import_seed(cfg, conn, now)

    cls = cache(lambda url: classify(url, cfg))
    succ = companies.load_successors(cfg.path("successors"))
    with transaction(conn):
        on_list = companies.refresh(conn, listings, {l["id"] for l in open_now}, cls, succ)
        events = apply_listings(conn, run_id, listings, open_now, on_list, rules, cls, now)
        notes = {"events": dict(events), "warnings": check.warnings, "crossed_stale": check.crossed_stale,
                 "readme_sha": check.readme_sha}
        conn.execute(
            """UPDATE runs SET finished_at = ?, upstream_sha = ?, upstream_time = ?, readme_count = ?,
                 computed_count = ?, ok = 1, notes = ? WHERE id = ?""",
            (now_iso(), sha, now_iso(upstream_time), check.readme_count, len(open_now), json.dumps(notes), run_id))

    by_system = Counter((cls(l["url"])[1], cls(l["url"])[0]) for l in open_now)
    return SyncResult(run_id, sha, upstream_time, check, len(open_now), by_system, events, seeded,
                      companies.summary(conn))
