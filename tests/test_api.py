from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from internship_autopilot import applications
from internship_autopilot.server import create_app, open_command
from internship_autopilot.simplify import SyncError
from internship_autopilot.sync import run_sync

from .conftest import NOW, listing


@pytest.fixture
def client(project, upstream, conn, monkeypatch):
    upstream.publish([
        listing("gh", company="Acme"),
        listing("wd", company="Beta", url="https://beta.wd1.myworkdayjobs.com/x", degrees=["PhD"]),
        listing("rm", company="Gamma", url="https://jobs.lever.co/gamma/1", locations=["Remote in USA"]),
    ], readme_count=3)
    run_sync(project, conn, now=NOW)
    opened: list[str] = []
    monkeypatch.setattr("internship_autopilot.server.open_url", lambda cfg, url: opened.append(url))
    c = TestClient(create_app(project))
    c.opened = opened
    return c


def test_roles_and_server_side_filters(client):
    assert len(client.get("/api/roles").json()["roles"]) == 3
    def ids(**params):
        return {r["id"] for r in client.get("/api/roles", params={"view": "open", **params}).json()["roles"]}
    assert ids(degree="bachelors") == {"gh", "rm"}
    assert ids(tier="Easy apply") == {"gh", "rm"}
    assert ids(remote=True) == {"rm"}
    assert ids(q="beta") == {"wd"}


def test_state_open_and_mark_applied(client):
    r = client.patch("/api/roles/gh/state", json={"priority": 3, "notes": "referral from Sam", "skipped": True}).json()
    assert (r["priority"], r["notes"], r["skipped"]) == (3, "referral from Sam", True)
    assert client.patch("/api/roles/gh/state", json={"priority": 5}).status_code == 400
    assert client.patch("/api/roles/nope/state", json={"priority": 1}).status_code == 404

    assert client.post("/api/roles/gh/open").json()["opened_at"]
    assert client.opened == ["https://job-boards.greenhouse.io/acme/jobs/1"]

    app = client.post("/api/applications", json={"role_id": "gh"}).json()
    assert (app["company"], app["status"], app["tier"]) == ("Acme", "Applied", "Easy apply")
    again = client.post("/api/applications", json={"role_id": "gh"}).json()
    assert again["id"] == app["id"]  # one application per role
    hidden = {r["id"] for r in client.get("/api/roles", params={"view": "open", "hide_applied": True}).json()["roles"]}
    assert "gh" not in hidden


def test_status_changes_write_history(client):
    app = client.post("/api/applications", json={"company": "Outside Co", "title": "Intern", "url": "https://x.com"}).json()
    moved = client.patch(f"/api/applications/{app['id']}", json={"status": "OA"}).json()
    assert [(e["from_status"], e["to_status"]) for e in moved["history"]] == [(None, "Applied"), ("Applied", "OA")]
    assert client.patch(f"/api/applications/{app['id']}", json={"status": "Hired!"}).status_code == 400
    assert client.post("/api/applications", json={"company": "No title"}).status_code == 400


def test_status_reports_sync_error(client, project, upstream, conn):
    upstream.publish([listing("x")], readme_count=7)
    with pytest.raises(SyncError):
        run_sync(project, conn, now=NOW)
    s = client.get("/api/status").json()
    assert "Count mismatch" in s["error"]
    assert s["counts"] == {"easy": 2, "other": 1}  # last good data still shown


def test_rejects_foreign_host(client):
    assert client.get("/api/status", headers={"host": "evil.example"}).status_code == 400


def test_flags_and_stats(conn):
    today = date(2026, 10, 15)
    def app(status, applied_days_ago, oa=None):
        d = (today - timedelta(days=applied_days_ago)).isoformat()
        return {"status": status, "date_applied": d, "status_date": d, "oa_deadline": oa}
    assert applications.flags(app("Applied", 22), today) == ["Follow up?"]
    assert applications.flags(app("Applied", 10), today) == []
    assert applications.flags(app("Interview", 31), today) == ["Gone quiet"]
    assert applications.flags(app("Offer", 90), today) == []
    assert applications.flags(app("OA", 1, oa="2026-10-17"), today) == ["OA due soon"]
    assert applications.flags(app("Rejected", 1, oa="2026-10-17"), today) == []


def test_open_command_uses_config_and_refuses_non_web_links(project):
    assert open_command(project, "https://a.com/x") == ["open", "-a", "Google Chrome", "https://a.com/x"]
    with pytest.raises(Exception, match="non-web"):
        open_command(project, "file:///etc/passwd")


def test_open_url_falls_back_to_default_browser_and_fails_loudly(project, monkeypatch):
    from fastapi import HTTPException

    from internship_autopilot import server
    calls: list[list[str]] = []

    def run(cmd, missing_app=True, default_fails=False):
        calls.append(cmd)
        if cmd[:2] == ["open", "-a"] and missing_app:
            return "Unable to find application named 'Google Chrome'"
        return "boom" if default_fails else None
    monkeypatch.setattr(server, "_run_open", run)
    note = server.open_url(project, "https://a.com/x")
    assert calls[-1] == ["open", "https://a.com/x"] and "default browser" in note and "Google Chrome" in note

    monkeypatch.setattr(server, "_run_open", lambda cmd: run(cmd, default_fails=True))
    with pytest.raises(HTTPException, match="Couldn't open"):
        server.open_url(project, "https://a.com/x")

    monkeypatch.setattr(server, "_run_open", lambda cmd: run(cmd, missing_app=False))
    assert server.open_url(project, "https://a.com/x") is None
