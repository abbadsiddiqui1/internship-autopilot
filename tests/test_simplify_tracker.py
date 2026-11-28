"""My Simplify tracker's text marks the roles it lists as applied (never the ones I only saved)."""
from internship_autopilot.sync import run_sync

from .conftest import NOW, api_client, listing

TRACKER = """Tracker
Applied (2)
Acme Robotics
Software Engineer Intern
Austin, TX · Applied Nov 20
Globex
Data Science Intern
Remote · Interviewing
Saved (1)
Initech
Software Engineer Intern
New York, NY · Saved
"""


def test_tracker_rows_mark_roles_applied(upstream, project, conn):
    upstream.publish([listing("a", company="Acme Robotics"), listing("g", company="Globex", title="Data Science Intern"),
                      listing("i", company="Initech"), listing("o", company="Other Co")], readme_count=4)
    run_sync(project, conn, now=NOW)
    c = api_client(project)
    res = c.post("/api/ext/simplify", json={"url": "https://simplify.jobs/tracker", "text": TRACKER}).json()
    assert sorted(m["id"] for m in res["marked"]) == ["a", "g"]
    apps = {r["role_id"] for r in conn.execute("SELECT role_id FROM applications")}
    assert apps == {"a", "g"}
    # Sending the same page again marks nothing new.
    assert c.post("/api/ext/simplify", json={"url": "https://simplify.jobs/tracker", "text": TRACKER}).json()["marked"] == []


def test_simplify_job_data_marks_applied_jobs_by_link_or_name(upstream, project, conn):
    import json
    upstream.publish([listing("a", company="Acme Robotics", url="https://jobs.lever.co/acme/11111111-2222-3333-4444-555555555555"),
                      listing("g", company="Globex", title="Data Science Intern"),
                      listing("i", company="Initech"), listing("o", company="Other Co")], readme_count=4)
    run_sync(project, conn, now=NOW)
    data = {"data": [
        {"status": "APPLIED", "job": {"title": "Different Title", "company": {"name": "Acme"},
                                      "url": "https://jobs.lever.co/acme/11111111-2222-3333-4444-555555555555/apply"}},
        {"status": "Interviewing", "company_name": "Globex", "title": "Data Science Intern"},
        {"status": "SAVED", "company_name": "Initech", "title": "Software Engineer Intern"},
    ]}
    c = api_client(project)
    res = c.post("/api/ext/simplify", json={"url": "https://simplify.jobs/tracker", "json": json.dumps(data),
                                            "source_url": "https://api.simplify.jobs/v2/tracker"}).json()
    assert sorted(m["id"] for m in res["marked"]) == ["a", "g"]
    # A page that only lists jobs marks nothing.
    listing_text = "Recommended\nOther Co\nSoftware Engineer Intern\nApply now"
    assert c.post("/api/ext/simplify", json={"url": "https://simplify.jobs/jobs", "text": listing_text}).json()["marked"] == []


def test_simplify_tracker_format_matches_by_job_id_and_skips_saved(upstream, project, conn):
    import json
    a, s = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
    upstream.publish([listing(a, company="Acme"), listing(s, company="Initech")], readme_count=2)
    run_sync(project, conn, now=NOW)
    item = lambda rid, statuses: {"job_posting_url": f"https://simplify.jobs/jobs/click/{rid}", "job_posting_title": "x",  # noqa: E731
                                  "company": {"name": "y"}, "status_events": [{"status": x} for x in statuses]}
    data = {"total": 2, "items": [item(a, [1, 2]), item(s, [1])]}
    res = api_client(project).post("/api/ext/simplify", json={
        "url": "https://simplify.jobs/tracker", "json": json.dumps(data),
        "source_url": "https://api.simplify.jobs/v2/candidate/me/tracker/?page=0&size=25"}).json()
    assert [m["id"] for m in res["marked"]] == [a]
