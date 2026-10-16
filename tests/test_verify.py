import asyncio
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import respx

from internship_autopilot import ats, verify
from internship_autopilot.http import FetchResult
from internship_autopilot.sync import run_sync

from .conftest import NOW, listing

FIXTURES = Path(__file__).parent / "fixtures" / "ats"


def fr(url="https://acme.com/careers", status=200, body="<title>Careers at Acme</title>", final=None, **kw):
    return FetchResult(url=url, final_url=final or url, status=status, body=body, chain=[(url, status)], **kw)


@pytest.mark.parametrize("result, verdict", [
    (fr(), verify.OK),
    (fr(final="https://acme.io/jobs"), verify.MOVED),
    (fr(final="https://job-boards.greenhouse.io/acme"), verify.ON_ATS),
    (fr(url="https://www.bamboohr.com/about/careers.php", final="https://www.bamboohr.com/careers/"), verify.OK),
    (fr(status=404), verify.NOT_FOUND),
    (fr(status=410), verify.NOT_FOUND),
    (fr(body="<title>Page Not Found | Acme</title>"), verify.NOT_FOUND),
    (fr(status=403), verify.BLOCKED),
    (fr(status=999), verify.BLOCKED),
    (fr(body="<title>Just a moment...</title>"), verify.BLOCKED),
    (fr(body="<html><title>acme.com</title>This domain is for sale! Buy this domain at HugeDomains</html>"), verify.PARKED),
    (fr(status=None, error_kind="dns", error="ConnectError: nodename nor servname provided"), verify.DEAD),
    (fr(status=None, error_kind="tls", error="ConnectError: SSL: CERTIFICATE_VERIFY_FAILED"), verify.DEAD),
    (fr(status=None, error_kind="timeout", error="ReadTimeout"), verify.TIMEOUT),
    (fr(status=500), verify.ERROR),
    (fr(status=None, error_kind="redirects", error="More than 10 redirects"), verify.ERROR),
])
def test_verdicts(result, verdict):
    assert verify.judge(result.url, result).verdict == verdict


def test_detect_boards_in_page_html():
    html = ('<iframe src="https://boards.greenhouse.io/embed/job_board?for=acmeco"></iframe>'
            '<a href="https://jobs.lever.co/acme-labs/123">x</a>'
            '<script src="https://acme.wd5.myworkdayjobs.com/en-US/External"></script>')
    assert ats.detect_boards(html) == [
        ats.Board("Greenhouse", "acmeco"), ats.Board("Lever", "acme-labs"), ats.Board("Workday", "acme|wd5|External")]


@pytest.mark.parametrize("system", ["Greenhouse", "Lever", "Ashby", "Workday", "Workable", "Recruitee"])
def test_saved_live_api_responses_parse(system):
    """Each endpoint was called once against a live company (scripts/capture_ats_fixtures.py)."""
    data = json.loads((FIXTURES / f"{system.lower()}.json").read_text())["data"]
    jobs = ats.parse_board_response(system, data)
    assert jobs and all(j["title"] for j in jobs)


def test_internship_filter():
    assert ats.is_internship("Software Engineering Intern - Summer 2027")
    assert ats.is_internship("Co-op, Hardware")
    assert ats.is_internship("Summer 2027 Analyst")
    assert not ats.is_internship("Internal Tools Engineer")
    assert not ats.is_internship("International Sales Manager")


@pytest.fixture
def companies_db(upstream, project, conn):
    upstream.publish([listing("gh1", company="Phoenix", url="https://job-boards.greenhouse.io/phoenixco/jobs/1")],
                     readme_count=1)
    run_sync(project, conn, now=NOW)
    conn.executemany(
        "INSERT INTO companies (name, link_2018, link_status, working_link, watch) VALUES (?, ?, ?, ?, 0)",
        [("Phoenix", "http://phoenix.example/careers", "Works", "http://phoenix.example/careers"),
         ("Goneco", "https://goneco.example/jobs", "Works", "https://goneco.example/jobs"),
         ("Walled", "https://walled.example/careers", "Works", "https://walled.example/careers"),
         ("Steady", "https://steady.example/careers", "Works", "https://steady.example/careers"),
         ("Slack", "https://slack.com/careers", "Acquired or renamed - new link", "https://slack.com/careers"),
         ("Renamedco", "https://oldname.example/jobs", "Moved - new link", "https://newname.example/careers")])
    return conn


GH_JOBS = {"jobs": [{"title": "Software Intern, Summer 2027", "absolute_url": "https://x/1", "location": {"name": "NYC"}},
                    {"title": "Staff Engineer", "absolute_url": "https://x/2", "location": {"name": "NYC"}}]}


def mock_web(router):
    dns = httpx.ConnectError("[Errno 8] nodename nor servname provided, or not known")
    router.get("https://phoenix.example/careers").mock(side_effect=dns)
    router.get("http://phoenix.example/careers").mock(side_effect=dns)
    router.get("https://job-boards.greenhouse.io/phoenixco").mock(return_value=httpx.Response(200, text="<title>Phoenix jobs</title>"))
    router.get("https://boards-api.greenhouse.io/v1/boards/phoenixco/jobs").mock(return_value=httpx.Response(200, json=GH_JOBS))
    router.get("https://goneco.example/jobs").mock(side_effect=dns)
    router.get(url__startswith="https://boards-api.greenhouse.io/v1/boards/goneco").mock(return_value=httpx.Response(404))
    router.get("https://oldname.example/jobs").mock(side_effect=dns)
    router.get("https://newname.example/careers").mock(return_value=httpx.Response(200, text="<title>Join us</title>"))
    router.get("https://walled.example/careers").mock(return_value=httpx.Response(403, text="nope"))
    router.get("https://steady.example/careers").mock(return_value=httpx.Response(
        200, text='<title>Careers</title><a href="https://jobs.lever.co/steady">Open roles</a>'))
    router.get(url__startswith="https://api.lever.co/v0/postings/steady").mock(return_value=httpx.Response(
        200, json=[{"text": "Data Science Intern", "hostedUrl": "https://jobs.lever.co/steady/1", "categories": {}}]))
    router.get("https://slack.com/careers").mock(return_value=httpx.Response(301, headers={"location": "https://www.salesforce.com/company/careers/"}))
    router.get("https://www.salesforce.com/company/careers/").mock(return_value=httpx.Response(200, text="<title>Careers</title>"))
    router.route().mock(return_value=httpx.Response(404))  # anything else: not found


def test_verify_replacement_chain_and_cache(project, companies_db, monkeypatch):
    conn = companies_db
    monkeypatch.setattr("internship_autopilot.http.asyncio.sleep", lambda *_: _noop())  # no retry backoff in tests
    with respx.mock(assert_all_called=False) as router:
        mock_web(router)
        s = asyncio.run(verify.run_verify(project, conn, use_llm=False, now=NOW))
    co = {r["name"]: dict(r) for r in conn.execute("SELECT * FROM companies")}

    # Dead link replaced by the company's own job board found in Simplify data
    assert co["Phoenix"]["verdict"] == "DEAD"
    assert co["Phoenix"]["link_status"] == "Moved - new link"
    assert co["Phoenix"]["working_link"] == "https://job-boards.greenhouse.io/phoenixco"
    assert "Simplify job board" in co["Phoenix"]["checked_by"]
    assert (co["Phoenix"]["ats_system"], co["Phoenix"]["ats_interns_open"]) == ("Greenhouse", 1)

    # Nothing found: marked gone, with the reason and everything tried
    assert co["Goneco"]["link_status"] == "Company gone"
    assert "Tried:" in co["Goneco"]["link_note"] and "Claude web search: skipped" in co["Goneco"]["link_note"]
    assert co["Goneco"]["problem"]

    # Blocked: left for me, status unchanged
    assert (co["Walled"]["verdict"], co["Walled"]["link_status"]) == ("BLOCKED", "Works")
    assert "by hand" in co["Walled"]["problem"]

    # Working page: its Lever board is detected and internships counted
    assert (co["Steady"]["link_status"], co["Steady"]["ats_system"], co["Steady"]["ats_interns_open"]) == ("Works", "Lever", 1)

    # 2018 domain is dead but the current link works: Moved, no replacement search
    assert (co["Renamedco"]["link_status"], co["Renamedco"]["working_link"]) == ("Moved - new link", "https://newname.example/careers")
    assert co["Renamedco"]["problem"] is None

    # Acquired company still redirects to the successor
    assert co["Slack"]["link_status"] == "Acquired or renamed - new link"
    assert all(co[n]["checked_at"] for n in co)
    assert s["blocked"] == ["Walled"]

    # Rerun within 24 hours: every link from the cache, no company-site requests
    with respx.mock(assert_all_called=False) as router:
        mock_web(router)
        s2 = asyncio.run(verify.run_verify(project, conn, use_llm=False, now=NOW + timedelta(hours=2)))
        site_calls = [c for c in router.calls if "greenhouse" not in str(c.request.url) and "lever" not in str(c.request.url)]
    assert site_calls == []
    assert s2["cache_hits"] >= 6
    assert Path(s2["report"]).exists()


async def _noop():
    return None


def test_llm_link_must_be_on_company_successor_or_ats_domain(project, companies_db):
    v = verify.Verifier.__new__(verify.Verifier)
    v.succ = verify.companies.load_successors(project.path("successors"))
    assert v.acceptable_llm_link("https://careers.goneco.example/jobs", "Goneco", ["https://goneco.example/jobs"])
    assert v.acceptable_llm_link("https://jobs.lever.co/goneco", "Goneco", ["https://goneco.example/jobs"])
    assert not v.acceptable_llm_link("https://random-blog.example/goneco-careers", "Goneco", ["https://goneco.example/jobs"])
    assert v.acceptable_llm_link("https://careers.salesforce.com/en/jobs", "Slack", ["https://slack.com/careers"])


def test_same_page():
    assert verify.same_page("http://www.acme.com/careers/", "https://acme.com/careers#jobs")
    assert not verify.same_page("https://www.acme.com/jobs", "https://careers.acme.com/")
    assert not verify.same_page("https://acme.com/about/jobs", "https://acme.com/about/careers")


def test_manual_check_of_blocked_site_is_kept_by_later_runs(project, companies_db, monkeypatch):
    from internship_autopilot import companies

    conn = companies_db
    monkeypatch.setattr("internship_autopilot.http.asyncio.sleep", lambda *_: _noop())
    with respx.mock(assert_all_called=False) as router:
        mock_web(router)
        asyncio.run(verify.run_verify(project, conn, use_llm=False, now=NOW))
    assert companies.record_manual_check(conn, "Walled", "broken", "https://careers.walled.example/", "2026-10-16T00:00:00+00:00")
    row = conn.execute("SELECT * FROM companies WHERE name = 'Walled'").fetchone()
    assert (row["link_status"], row["working_link"], row["problem"]) == ("Moved - new link", "https://careers.walled.example/", None)
    with respx.mock(assert_all_called=False) as router:
        mock_web(router)
        asyncio.run(verify.run_verify(project, conn, use_llm=False, now=NOW + timedelta(days=8)))
    row = conn.execute("SELECT * FROM companies WHERE name = 'Walled'").fetchone()
    assert (row["checked_by"], row["link_status"], row["problem"]) == ("Checked by hand", "Moved - new link", None)
