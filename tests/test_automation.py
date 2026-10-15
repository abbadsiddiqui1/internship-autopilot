import json
import plistlib
import sys
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from internship_autopilot import notify, schedule, today
from internship_autopilot.backup import backup
from internship_autopilot.server import create_app
from internship_autopilot.simplify import SyncError
from internship_autopilot.sync import run_sync

from .conftest import NOW, listing

RECORDER = "import json, sys; open(sys.argv[1], 'a').write(json.dumps(sys.argv[2:]) + '\\n')"


@pytest.fixture
def sent(project, tmp_path):
    out = tmp_path / "notifications.jsonl"
    project.raw["notify_command"] = [sys.executable, "-c", RECORDER, str(out)]
    def read():
        return [json.loads(line) for line in out.read_text().splitlines()] if out.exists() else []
    return read


def test_forced_sync_with_new_roles_notifies_and_shows_in_today(upstream, project, conn, sent):
    upstream.publish([listing("old")], readme_count=1)
    run_sync(project, conn, now=NOW)
    today.mark_seen(conn, NOW)  # I looked at Today after the first sync

    conn.execute("INSERT INTO companies (name, watch) VALUES ('Beta Corp', 1)")
    upstream.publish([
        listing("old"),
        listing("gh-new", company="Acme"),
        listing("wd-new", company="Beta", url="https://beta.wd1.myworkdayjobs.com/x/job/1"),
        listing("phd-only", company="Gamma", degrees=["PhD"]),  # open upstream, but fails my default degree filter
    ], readme_count=4)
    result = run_sync(project, conn, now=NOW + timedelta(minutes=5))
    s = notify.after_sync(project, conn, result)

    assert s == {"total": 2, "easy": 1, "watched": ["Beta Corp"]}
    title, message, subtitle = sent()[-1]
    assert (title, message) == ("Internship Autopilot", "2 new roles, 1 Easy apply")
    assert "Beta Corp" in subtitle

    d = TestClient(create_app(project)).get("/api/today").json()
    assert d["headline"] == "2 new roles, 1 Easy apply"
    assert [r["id"] for r in d["new_roles"]][:1] == ["gh-new"]  # Easy apply first
    assert {r["id"] for r in d["new_roles"]} == {"gh-new", "wd-new", "phd-only"}
    assert {r["id"] for r in d["new_roles"] if r["passes_filters"]} == {"gh-new", "wd-new"}


def test_saved_filters_drive_notifications(upstream, project, conn, sent):
    client = TestClient(create_app(project))
    client.put("/api/settings/roles.filters", json={"value": {"categories": ["Quantitative Finance"], "degree": "any"}})
    upstream.publish([listing("swe"), listing("quant", category="Quant")], readme_count=2)
    result = run_sync(project, conn, now=NOW)
    assert notify.after_sync(project, conn, result)["total"] == 1
    assert sent()[-1][1] == "1 new role, 1 Easy apply"


def test_nothing_new_sends_nothing(upstream, project, conn, sent):
    upstream.publish([listing("a")], readme_count=1)
    run_sync(project, conn, now=NOW)
    result = run_sync(project, conn, now=NOW)
    assert notify.after_sync(project, conn, result) is None


def test_failed_sync_notifies(project, sent):
    notify.sync_failed(project, "Count mismatch: README.md at abc says 3 open roles, computed 2\nmore")
    assert sent()[-1][0] == "Internship Autopilot: sync stopped"
    assert sent()[-1][1].startswith("Count mismatch")


def test_link_problems_listed_in_today_once(project, conn):
    conn.execute("INSERT INTO companies (name, watch, problem, verdict) VALUES ('Goneco', 0, 'Company gone: DEAD', 'DEAD')")
    assert [p["company"] for p in today.digest(conn)["problems"]] == ["Goneco"]
    today.mark_seen(conn)
    assert today.digest(conn)["problems"] == []


def test_stale_starred_roles(upstream, project, conn):
    upstream.set_earliest(1777618800)
    upstream.publish([listing("old-star", days_ago=50), listing("fresh-star", days_ago=3)], readme_count=2)
    run_sync(project, conn, now=NOW)
    conn.execute("INSERT INTO role_state (role_id, priority) VALUES ('old-star', 2), ('fresh-star', 3)")
    stale = today.digest(conn)["stale_starred"]
    assert [(r["id"], r["days_left"]) for r in stale] == [("old-star", 9)]


def test_backup_keeps_newest_30(project, conn):
    for i in range(33):
        backup(project, now=datetime(2026, 9, 1) + timedelta(days=i))
    files = sorted(p.name for p in project.path("backups_dir").glob("autopilot-*.db"))
    assert len(files) == 30 and files[0] == "autopilot-2026-09-04.db" and files[-1] == "autopilot-2026-10-03.db"


def test_launch_agents(project):
    p = schedule.plists(project, uv="/opt/homebrew/bin/uv")
    assert set(p) == {"server", "sync", "verify", "backup"}
    assert p["server"]["KeepAlive"] is True and p["server"]["RunAtLoad"] is True
    assert p["sync"]["StartCalendarInterval"] == [{"Hour": 8, "Minute": 0}, {"Hour": 18, "Minute": 0}]
    assert p["verify"]["StartCalendarInterval"] == [{"Weekday": 0, "Hour": 9, "Minute": 0}]
    assert p["sync"]["ProgramArguments"][-2:] == ["intern", "sync"]
    plistlib.dumps(p["sync"])  # serializable
    with pytest.raises(SyncError):
        raise SyncError("x")
