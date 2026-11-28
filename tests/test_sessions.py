"""Phase 10 (SPEC §15.6): background prep after sync, the daily budget, apply sessions and similarity
against what I actually submitted. Prep itself is stubbed: these tests are about what gets prepared when."""
from datetime import timedelta

import pytest

from internship_autopilot import autoprep, ext, notify, prep, roles, sessions
from internship_autopilot.sync import run_sync

from .conftest import NOW, api_client, listing


@pytest.fixture
def sent(project, monkeypatch):
    calls = []
    monkeypatch.setattr(notify, "notify", lambda cfg, title, message, subtitle="": calls.append(message))
    return calls


def fake_prepare(conn, log):
    def run(role):
        log.append(role["id"])
        conn.execute("INSERT OR REPLACE INTO prep (role_id, created_at, drafts_json) VALUES (?, ?, '{}')",
                     (role["id"], NOW.isoformat()))
    return run


def sync_new(upstream, project, conn, new):
    upstream.publish([listing("old")], readme_count=1)
    run_sync(project, conn, now=NOW)
    upstream.publish([listing("old"), *new], readme_count=1 + len(new))
    return run_sync(project, conn, now=NOW + timedelta(minutes=5))


def test_new_matching_roles_are_prepared_after_sync_and_the_notification_says_so(upstream, project, conn, sent):
    result = sync_new(upstream, project, conn, [
        listing("wd", company="Beta", url="https://beta.wd1.myworkdayjobs.com/x/job/1", days_ago=1),
        listing("gh", company="Acme", days_ago=2),
        listing("phd", company="Gamma", degrees=["PhD"]),  # fails my default degree filter: not prepared
    ])
    done = []
    prepped = autoprep.after_sync(project, conn, result.run_id, fake_prepare(conn, done))
    assert done == ["gh", "wd"]  # Easy apply first, then the rest
    assert (prepped["queued"], prepped["ready"], prepped["waiting"]) == (2, 2, 0)
    notify.after_sync(project, conn, result, prepped)
    assert sent[-1] == "2 new roles, 1 Easy apply · 2 ready to apply"


def test_the_daily_budget_stops_background_prep_and_today_says_so(upstream, project, conn, sent):
    project.raw["prep"] = {"auto": {"enabled": True, "max_per_day": 2}}
    result = sync_new(upstream, project, conn, [listing(f"r{i}", company=f"Co {i}", days_ago=i + 1) for i in range(3)])
    done = []
    prepped = autoprep.after_sync(project, conn, result.run_id, fake_prepare(conn, done))
    assert done == ["r0", "r1"]  # newest first, then the budget
    assert prepped["limit_hit"] and prepped["waiting"] == 1 and prepped["used_today"] == 2
    notify.after_sync(project, conn, result, prepped)
    assert "1 more wait for tomorrow's prep budget" in sent[-1]
    t = api_client(project).get("/api/today").json()
    assert t["autoprep"]["limit_hit"] is True and t["autoprep"]["waiting"] == 1
    assert [r["id"] for r in t["ready"]] == ["r0", "r1"]
    # The next day the rest is prepared.
    later = autoprep.process(project, conn, fake_prepare(conn, done), now=NOW + timedelta(days=2))
    assert done[-1] == "r2" and later["waiting"] == 0


def test_a_failed_prep_is_recorded_and_the_rest_still_run(upstream, project, conn):
    result = sync_new(upstream, project, conn, [listing("a", company="A"), listing("b", company="B", days_ago=6)])
    autoprep.enqueue_new(conn, result.run_id)

    def flaky(role):
        if role["id"] == "a":
            raise RuntimeError("posting closed")
        fake_prepare(conn, [])(role)
    out = autoprep.process(project, conn, flaky)
    assert out["errors"][0]["role_id"] == "a" and [r["id"] for r in autoprep.ready(conn)] == ["b"]
    assert api_client(project).get("/api/today").json()["prep_errors"] == [{"role_id": "a", "error": "RuntimeError: posting closed"}]


def test_roles_already_applied_to_or_prepped_are_not_queued(upstream, project, conn):
    upstream.publish([listing("old")], readme_count=1)
    run_sync(project, conn, now=NOW)
    upstream.publish([listing("old"), listing("x", company="X"), listing("y", company="Y")], readme_count=3)
    conn.execute("INSERT INTO prep (role_id, created_at) VALUES ('y', 'now')")
    result = run_sync(project, conn, now=NOW + timedelta(minutes=5))
    conn.execute("INSERT INTO applications (role_id, company, title, status) VALUES ('x', 'X', 't', 'Applied')")
    assert autoprep.enqueue_new(conn, result.run_id) == 0


@pytest.fixture
def three(upstream, project, conn, monkeypatch):
    upstream.publish([listing(i, company=f"Co {i}") for i in ("s1", "s2", "s3")], readme_count=3)
    run_sync(project, conn, now=NOW)
    opened = []
    monkeypatch.setattr("internship_autopilot.server.open_url", lambda cfg, url: opened.append(url))
    return opened


def test_session_opens_each_role_and_moves_on_after_i_submit(project, conn, three):
    c = api_client(project)
    s = c.post("/api/sessions", json={"role_ids": ["s1", "s2", "s3"]}).json()["session"]
    assert (s["current"]["id"], s["left"]) == ("s1", 2)
    assert len(three) == 1  # the first role opened in Chrome
    assert roles.get_role(conn, "s1")["opened_at"]

    # The extension sees the confirmation page: logged, and the side panel gets the session for Next role.
    logged = c.post("/api/ext/submitted", json={"role_id": "s1", "values": [], "url": "https://x/confirmation"}).json()
    assert logged["status"] == "Applied" and logged["session"]["id"] == s["id"]

    s = c.post(f"/api/sessions/{s['id']}/next").json()["session"]
    assert (s["current"]["id"], s["left"], s["applied"]) == ("s2", 1, 1)
    assert len(three) == 2

    s = c.post(f"/api/sessions/{s['id']}/next", json={"skip": True}).json()["session"]
    assert (s["current"]["id"], s["skipped"]) == ("s3", 1)
    s = c.post(f"/api/sessions/{s['id']}/next", json={"skip": True}).json()["session"]
    assert s["status"] == "done" and s["current"] is None and len(three) == 3
    assert c.get("/api/sessions/current").json()["session"] is None


def test_session_skips_roles_i_applied_to_meanwhile_and_match_prefers_its_role(project, conn, three):
    s = sessions.create(conn, ["s1", "s2", "s3", "nope"])
    assert s["total"] == 3  # unknown roles dropped
    conn.execute("INSERT INTO applications (role_id, company, title, status) VALUES ('s2', 'Co s2', 't', 'Applied')")
    s = sessions.advance(conn, s["id"], skip=True)
    assert s["current"]["id"] == "s3"
    m = api_client(project).get("/api/ext/match", params={"url": "https://careers.unknown.example/apply"}).json()
    assert (m["role"]["id"], m["how"]) == ("s3", "session")
    with pytest.raises(sessions.SessionError):
        sessions.create(conn, ["s2"])  # already applied


def test_i_submitted_it_logs_the_role_when_the_confirmation_page_was_missed(project, conn, three):
    c = api_client(project)
    s = c.post("/api/sessions", json={"role_ids": ["s1", "s2"]}).json()["session"]
    s = c.post(f"/api/sessions/{s['id']}/next", json={"applied": True}).json()["session"]
    assert (s["current"]["id"], s["applied"], s["skipped"]) == ("s2", 1, 0)
    app = conn.execute("SELECT status FROM applications WHERE role_id = 's1'").fetchone()
    assert app["status"] == "Applied"
    # So a later session never offers it again.
    with pytest.raises(sessions.SessionError):
        sessions.create(conn, ["s1"])


def test_a_role_skipped_in_one_session_is_left_out_of_later_ones(project, conn, three):
    s = sessions.create(conn, ["s1", "s2"])
    sessions.advance(conn, s["id"], skip=True)
    assert [r["id"] for r in sessions.create(conn, ["s1", "s2", "s3"])["roles"]] == ["s2", "s3"]


def test_the_same_job_under_another_link_counts_as_applied(project, conn, three):
    conn.execute("UPDATE roles SET company = 'Co', title = 'SWE Intern' WHERE id IN ('s1', 's2')")
    conn.execute("INSERT INTO applications (role_id, company, title, status) VALUES ('s1', 'Co', 'SWE Intern', 'Applied')")
    assert [r["id"] for r in sessions.create(conn, ["s1", "s2", "s3"])["roles"]] == ["s3"]


def test_session_from_today_ready_list(project, conn, three):
    for rid in ("s3", "s1"):
        conn.execute("INSERT INTO prep (role_id, created_at) VALUES (?, 'now')", (rid,))
    s = api_client(project).post("/api/sessions", json={}).json()["session"]
    assert [r["id"] for r in s["roles"]] == [r["id"] for r in autoprep.ready(conn)]
    assert {r["id"] for r in s["roles"]} == {"s1", "s3"}


def test_similarity_compares_against_what_i_actually_submitted(project, conn, three):
    sent_text = "I want to build developer tools because I love making other engineers faster at their jobs."
    ext.record_submitted(project, conn, "s1", [{"key": "why", "label": "Why us?", "value": sent_text}], "https://x")
    close = sent_text.replace("love", "really love")
    flag = prep.similar_to_submitted(conn, "s2", close)
    assert flag and flag["company"] == "Co s1" and flag["question"] == "Why us?"
    assert prep.similar_to_submitted(conn, "s2", "Robots and satellites are what I want to work on all summer long.") is None
