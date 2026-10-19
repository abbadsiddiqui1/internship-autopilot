"""Build .e2e/: a throwaway config + database for the Playwright tests (never touches data/autopilot.db).

Seeds the Oct 15 snapshot, adds synthetic roles so there are 2,000+, and adds old applications so the
auto-flags have something to show. `open_command` is a no-op so tests never launch Chrome."""
import json
import shutil
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from internship_autopilot.config import load_config  # noqa: E402
from internship_autopilot.db import connect, now_iso  # noqa: E402
from internship_autopilot.seed import import_seed  # noqa: E402

E2E = ROOT / ".e2e"
PORT = 8766


def main() -> None:
    shutil.rmtree(E2E, ignore_errors=True)
    E2E.mkdir()
    raw = yaml.safe_load((ROOT / "config.yaml").read_text())
    raw.update({
        "simplify_repo": "../sources/Summer2027-Internships",
        "easy_repo": "../sources/easy-application",
        "seed_dir": "../data",
        "successors": "../data/successors.yaml",
        "database": "autopilot.db",
        "backups_dir": "backups",
        "profile_dir": "profile",
        "prep_dir": "prep",
        "logs_dir": "logs",
        "open_command": ["true", "{url}"],
        "notify_command": ["true"],
    })
    raw["server"] = {"host": "127.0.0.1", "port": PORT}
    (E2E / "config.yaml").write_text(yaml.safe_dump(raw, sort_keys=False))
    cfg = load_config(E2E / "config.yaml")
    conn = connect(cfg.path("database"))
    import_seed(cfg, conn)

    now = datetime.now(UTC)
    rows = []
    for i in range(150):
        easy = i % 2 == 0
        posted = int((now - timedelta(days=i % 40)).timestamp())
        rows.append((
            f"e2e-{i:03d}", f"Zzsynthetic Co {i:03d}", f"Synthetic Intern {i:03d}", "Software Engineering",
            json.dumps(["Remote in USA"] if i % 3 == 0 else ["Austin, TX"]), json.dumps(["Summer 2027"]),
            json.dumps([]), "Other",
            f"https://jobs.lever.co/zz{i}/1" if easy else f"https://zz{i}.wd1.myworkdayjobs.com/x/job/1",
            "", "", "Simplify", posted, posted, "Lever" if easy else "Workday",
            "Easy apply" if easy else "Everything else",
            "One page, no account, resume upload fills most fields" if easy else "Usually needs an account and a multi-step form",
            0, 1, now_iso(now - timedelta(days=i % 6)), now_iso(now),
        ))
    conn.executemany(
        """INSERT INTO roles (id, company, title, category, locations, terms, degrees, sponsorship, url, simplify_url,
             company_url, source, date_posted, date_updated, system, tier, tier_reason, on_easy_list, is_open,
             first_seen_at, last_seen_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", rows)

    # Three roles already prepared in the background: Today's "Ready to apply" list.
    for rid in ("e2e-120", "e2e-122", "e2e-124"):  # older roles other tests don't act on
        conn.execute("INSERT INTO prep (role_id, created_at, model, drafts_json) VALUES (?, ?, NULL, '{}')",
                     (rid, now_iso(now)))

    today = date.today()
    apps = [
        ("Oldco Robotics", "Software Intern", "Applied", today - timedelta(days=25), None),
        ("Quietcorp", "Data Intern", "Recruiter screen", today - timedelta(days=40), None),
        ("Testable Inc", "Platform Intern", "OA", today - timedelta(days=5), today + timedelta(days=2)),
        ("Freshstart", "ML Intern", "Applied", today - timedelta(days=2), None),
    ]
    for company, title, status, applied, oa in apps:
        app_id = conn.execute(
            """INSERT INTO applications (company, title, url, tier, date_applied, status, status_date, oa_deadline)
               VALUES (?, ?, 'https://example.com/job', 'Everything else', ?, ?, ?, ?)""",
            (company, title, applied.isoformat(), status, applied.isoformat(), oa and oa.isoformat())).lastrowid
        conn.execute("INSERT INTO application_events (application_id, from_status, to_status, at, note) "
                     "VALUES (?, NULL, ?, ?, 'Seeded for tests')", (app_id, status, applied.isoformat()))
    conn.close()
    print(f"e2e environment ready in {E2E}")


if __name__ == "__main__":
    main()
