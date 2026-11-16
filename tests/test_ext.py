"""Phase 8 (SPEC §15.2–15.3): the locked-down local API and the extension's endpoints. Field lists below
are copied from the saved Together AI (Greenhouse) and Waabi (Lever) forms in tests/fixtures/forms."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from internship_autopilot import auth, ext, profile, roles
from internship_autopilot.prep import Posting, parse_greenhouse, run_prep
from internship_autopilot.server import create_app
from internship_autopilot.sync import run_sync

from .conftest import NOW, api_client, listing
from .test_prep import ANSWERS, GH_JOB, PROFILE, FakeLLM

EXT_ORIGIN = "chrome-extension://fdbfibhfiaaonjlakcekcnkogjmlkmhk"
GH_URL = "https://job-boards.greenhouse.io/togetherai/jobs/5267198007"
LEVER_URL = "https://jobs.lever.co/waabi/480d9d41-33d0-429a-8883-7f9ec305a30f/apply"

AUTH_OPTS = ["Yes, I am currently legally authorized to work in the country where the jobs is located.",
             "No, I am not currently legally authorized to work in the country where the job is located."]
SPONSOR_OPTS = ["Yes, I will require immigration sponsorship now to legally work in the country where the job is located.",
                "Yes, I will require immigration sponsorship in the future to legally work in the country where the job is located.",
                "No, I do not and will not require immigration sponsorship to legally work in the country where the job is located."]
GREENHOUSE_FIELDS = [
    {"key": "first_name", "label": "First Name", "type": "text", "required": True},
    {"key": "last_name", "label": "Last Name", "type": "text", "required": True},
    {"key": "preferred_name", "label": "Preferred First Name", "type": "text"},
    {"key": "email", "label": "Email", "type": "text", "required": True},
    {"key": "country", "label": "Country*", "type": "select", "required": True,
     "options": ["United States +1", "Afghanistan +93", "United States Minor Outlying Islands +1"]},
    {"key": "phone", "label": "Phone", "type": "text", "required": True},
    {"key": "candidate-location", "label": "Location (City)*", "type": "search", "required": True},
    {"key": "resume", "label": "Resume/CV", "type": "file", "required": True},
    {"key": "cover_letter", "label": "Cover Letter", "type": "file"},
    {"key": "school--0", "label": "School*", "type": "search", "required": True},
    {"key": "degree--0", "label": "Degree*", "type": "search", "required": True},
    {"key": "discipline--0", "label": "Discipline", "type": "search"},
    {"key": "end-month--0", "label": "End date month*", "type": "select", "required": True,
     "options": ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
                 "November", "December"]},
    {"key": "end-year--0", "label": "End date year", "type": "text", "required": True},
    {"key": "question_13168665007", "label": "LinkedIn Profile", "type": "text", "required": True},
    {"key": "question_13168666007", "label": "What is your expected graduation month & year?*", "type": "select",
     "required": True, "options": ["Already graduated", "Jan - April 2027", "May - Aug 2027", "Sept - Dec 2027",
                                   "Jan - April 2028", "May - Aug 2028", "Sept - Dec 2028", "Jan 2029 or later"]},
    {"key": "question_13168667007", "label": "Are you willing to work four days per week in our San Francisco office?*",
     "type": "select", "required": True, "options": ["Yes", "No"]},
    {"key": "question_13168668007", "label": "Are you legally authorized to work in the country where the job is located?*",
     "type": "select", "required": True, "options": AUTH_OPTS},
    {"key": "question_13168669007", "label": "Will you now or in the future require company sponsorship to retain or extend "
     "your work authorization in the country where the job is located?*", "type": "select", "required": True,
     "options": SPONSOR_OPTS},
    {"key": "4012865007", "label": "How would you describe your gender identity? (mark all that apply)",
     "type": "multi_select", "options": ["Man", "Non-binary", "Woman", "I prefer to self-describe", "I don't wish to answer"]},
    {"key": "4012867007", "label": "How would you describe your sexual orientation? (mark all that apply)",
     "type": "multi_select", "options": ["Gay", "Heterosexual", "I prefer to self-describe", "I don't wish to answer"]},
    {"key": "veteran_status", "label": "Veteran Status", "type": "select",
     "options": ["I am not a protected veteran", "I identify as one or more of the classifications of a protected veteran",
                 "I don't wish to answer"]},
    {"key": "question_99", "label": "Why do you want to intern at Together AI? (max 500 characters)", "type": "textarea",
     "required": True},
]
LEVER_FIELDS = [
    {"key": "resume", "label": "Resume/CV ✱", "type": "file", "required": True},
    {"key": "name", "label": "Full name ✱", "type": "text", "required": True},
    {"key": "email", "label": "Email ✱", "type": "text", "required": True},
    {"key": "org", "label": "Current company ✱", "type": "text", "required": True},
    {"key": "urls[LinkedIn or Personal Website ]", "label": "LinkedIn or Personal Website URL ✱", "type": "text", "required": True},
    {"key": "urls[Portfolio ]", "label": "Portfolio URL", "type": "text"},
    {"key": "urls[Transcripts (if applying for Co-op/Internship)]", "label": "Transcripts (if applying for Co-op/Internship) URL",
     "type": "text"},
    {"key": "cards[x][field0]", "label": "When are you available to start an internship? ✱", "type": "text", "required": True},
    {"key": "cards[x][field1]", "label": "How many months are you available to participate in an internship? ✱",
     "type": "text", "required": True},
    {"key": "cards[x][field5]", "label": "Will you now or in the future require immigration sponsorship for employment with Waabi? ✱",
     "type": "radio", "required": True, "options": ["Yes", "No", "Unsure"]},
]


@pytest.fixture
def me(project, upstream, conn):
    prof = {**PROFILE, "contact": {**PROFILE["contact"], "country": "United States"},
            "current_company": "Campus Lab",
            "eligibility": {**PROFILE["eligibility"], "available_terms": ["Summer 2027"]},
            "documents": {"resume": "profile/resume.pdf", "resumes": {"software": "profile/resumes/software.pdf"}}}
    profile.save_profile(project, prof)
    profile.save_answers(project, ANSWERS)
    pdf = project.path("profile_dir") / "resumes" / "software.pdf"
    pdf.parent.mkdir(parents=True, exist_ok=True)
    pdf.write_bytes(b"%PDF-1.4 software resume")
    (project.path("profile_dir") / "resume.pdf").write_bytes(b"%PDF-1.4 default resume")
    upstream.publish([listing("gh", company="Together AI", url=GH_URL, category="Software"),
                      listing("lv", company="Waabi", url=LEVER_URL, category="Quant")], readme_count=2)
    run_sync(project, conn, now=NOW)
    return project


def by_key(result, key):
    return next(f for f in result["fields"] if f["key"] == key)


# --- §15.2 the local API is locked down ------------------------------------------------------------------

def test_api_refuses_requests_without_the_token_or_from_other_sites(project):
    bare = TestClient(create_app(project))
    assert bare.get("/api/roles").status_code == 401
    token = auth.load_token(project)
    assert bare.get("/api/roles", headers={auth.HEADER: "wrong"}).status_code == 401
    assert bare.get("/api/roles", headers={auth.HEADER: token}).status_code == 200
    evil = {auth.HEADER: token, "Origin": "https://evil.example"}
    assert bare.post("/api/sync", headers=evil).status_code == 403  # even with the token
    assert bare.get("/api/profile", headers={"Origin": "https://evil.example"}).status_code == 403


def test_the_app_page_hands_the_ui_its_cookie(project):
    c = TestClient(create_app(project))
    page = c.get("/")
    cookie = page.headers["set-cookie"]
    assert "autopilot_token=" in cookie and "HttpOnly" in cookie and "SameSite=strict" in cookie
    assert c.get("/api/roles").status_code == 200  # the cookie now rides along, as in the browser
    assert c.post("/api/today/seen", headers={"Origin": "http://127.0.0.1:8765"}).status_code == 200


def test_pairing_gives_the_extension_the_token_once(project):
    app = api_client(project)
    code = app.get("/api/ext/pairing-code").json()["code"]
    bare = TestClient(create_app(project))  # a separate app instance has no code: codes live in memory
    assert bare.post("/api/ext/pair", json={"code": code}, headers={"Origin": EXT_ORIGIN}).status_code == 403
    assert app.post("/api/ext/pair", json={"code": code}).status_code == 403  # not from the extension
    assert app.post("/api/ext/pair", json={"code": code}, headers={"Origin": "https://evil.example"}).status_code == 403
    r = app.post("/api/ext/pair", json={"code": code.lower()}, headers={"Origin": EXT_ORIGIN})
    assert r.status_code == 200 and r.json()["token"] == auth.load_token(project)
    assert app.post("/api/ext/pair", json={"code": code}, headers={"Origin": EXT_ORIGIN}).status_code == 403  # one use


def test_wrong_pairing_guesses_burn_the_code(project):
    app = api_client(project)
    code = app.get("/api/ext/pairing-code").json()["code"]
    for _ in range(auth.PAIR_MAX_TRIES):
        app.post("/api/ext/pair", json={"code": "WRONGWRO"}, headers={"Origin": EXT_ORIGIN})
    assert app.post("/api/ext/pair", json={"code": code}, headers={"Origin": EXT_ORIGIN}).status_code == 403


# --- §15.3 which role is this page? ----------------------------------------------------------------------

def test_ats_ids_cover_posting_apply_and_embedded_pages():
    gh = {("greenhouse", "5267198007")}
    assert ext.ats_ids(GH_URL) == gh
    assert ext.ats_ids("https://job-boards.greenhouse.io/embed/job_app?for=togetherai&token=5267198007") == gh
    assert ext.ats_ids("https://www.together.ai/careers?gh_jid=5267198007") == gh
    lever = {("lever", "480d9d41-33d0-429a-8883-7f9ec305a30f")}
    assert ext.ats_ids(LEVER_URL) == lever == ext.ats_ids(LEVER_URL.removesuffix("/apply"))
    assert ext.ats_ids("https://acme.wd5.myworkdayjobs.com/en-US/Careers/job/Austin/Intern_JR-0123") == {("workday", "jr-0123")}


def test_match_role_by_job_id_then_recent_open(me, conn):
    m = ext.match_role(conn, "https://job-boards.greenhouse.io/embed/job_app?for=togetherai&token=5267198007")
    assert (m["role"]["id"], m["how"]) == ("gh", "id")
    assert ext.match_role(conn, LEVER_URL.removesuffix("/apply"))["role"]["id"] == "lv"
    assert ext.match_role(conn, "https://careers.unknown.example/job/1")["role"] is None
    roles.set_state(conn, "lv", opened_at=(NOW - timedelta(minutes=5)).isoformat())
    m = ext.match_role(conn, "https://careers.unknown.example/job/1", now=NOW)
    assert (m["role"]["id"], m["how"]) == ("lv", "recent")  # a guess the side panel lets me change
    assert ext.match_role(conn, "https://careers.unknown.example/job/1", now=NOW + timedelta(hours=1))["role"] is None


# --- §15.3 the fill plan ------------------------------------------------------------------------------------

def test_greenhouse_plan_copies_profile_facts_and_eligibility(me, conn):
    role = roles.get_role(conn, "gh")
    r = ext.plan(me, conn, role, GREENHOUSE_FIELDS)
    assert by_key(r, "first_name")["value"] == "Test"
    assert by_key(r, "country")["value"] == "United States +1"  # not the Minor Outlying Islands
    assert by_key(r, "preferred_name")["status"] == "skip"  # optional and blank: left empty quietly
    assert by_key(r, "phone")["status"] == "needs_input"  # required and missing from the profile
    loc = by_key(r, "candidate-location")
    assert (loc["action"], loc["search"], loc["match"], loc["status"]) == ("search", ["Austin"], "Austin, Texas", "review")
    school = by_key(r, "school--0")
    assert (school["action"], school["search"], school["match"]) == ("search", ["Example State University", "Example"],
                                                                      "Example State University")
    terms, _ = ext.search_terms("education.school", "University of Texas at Austin", {})
    assert terms == ["University of Texas at Austin", "Austin", "Texas"]  # the list finds "University of Texas - Austin"
    assert ext.search_terms("education.school", "Lakemont University, SUNY", {})[0][:2] == ["Lakemont University, SUNY", "Lakemont University"]
    assert by_key(r, "degree--0")["search"][0] == "Bachelor"  # "B.S." searches the Bachelor family
    assert by_key(r, "end-month--0")["value"] == "May"
    assert by_key(r, "end-year--0")["value"] == "2028"
    assert by_key(r, "question_13168666007")["value"] == "May - Aug 2028"
    assert by_key(r, "question_13168667007")["value"] == "Yes"  # four days a week in the office = onsite
    authorized = by_key(r, "question_13168668007")
    assert authorized["value"] == AUTH_OPTS[0] and authorized["eligibility"] is True and authorized["status"] == "fill"
    assert by_key(r, "question_13168669007")["value"] == SPONSOR_OPTS[2]
    for k in ("4012865007", "4012867007", "veteran_status"):
        assert by_key(r, k)["value"] == "I don't wish to answer"  # blank EEO = decline
    resume = by_key(r, "resume")
    assert (resume["action"], resume["file"], resume["source"]) == ("file", "resume", "profile/resumes/software.pdf")
    assert by_key(r, "cover_letter")["status"] == "skip"
    assert by_key(r, "question_99")["status"] == "pending"  # no prep yet: drafts come later
    assert r["resume"]["label"] == "SWE resume"


def test_plan_fills_reviewed_drafts_and_never_pastes_placeholders(me, conn):
    role = roles.get_role(conn, "gh")
    q = {"required": True, "label": "Why do you want to intern at Together AI? (max 500 characters)", "description": None,
         "fields": [{"name": "question_99", "type": "textarea", "values": []}]}
    job = {**GH_JOB, "questions": [*GH_JOB["questions"], q]}
    run_prep(me, conn, role, Posting("greenhouse", parse_greenhouse(job), "Together builds AI cloud.", GH_URL),
             FakeLLM("I want to build open AI infrastructure."))
    why = by_key(ext.plan(me, conn, role, GREENHOUSE_FIELDS), "question_99")
    assert (why["status"], why["action"], why["value"]) == ("review", "text", "I want to build open AI infrastructure.")

    run_prep(me, conn, role, Posting("greenhouse", parse_greenhouse(job), "x", GH_URL),
             FakeLLM("I like it. [NEEDS YOUR INPUT: a project with GPUs]"))
    why = by_key(ext.plan(me, conn, role, GREENHOUSE_FIELDS), "question_99")
    assert why["status"] == "needs_input" and why["action"] == "none" and "value" not in why


def test_lever_plan(me, conn):
    r = ext.plan(me, conn, roles.get_role(conn, "lv"), LEVER_FIELDS)
    assert by_key(r, "name")["value"] == "Test Person"
    assert by_key(r, "org")["value"] == "Campus Lab"
    assert by_key(r, "urls[LinkedIn or Personal Website ]")["value"] == "https://linkedin.com/in/test-person"
    assert by_key(r, "urls[Portfolio ]")["status"] == "skip"
    assert by_key(r, "urls[Transcripts (if applying for Co-op/Internship)]")["status"] == "skip"  # wants a link, not a file
    assert by_key(r, "cards[x][field0]")["value"] == "Summer 2027"
    assert by_key(r, "cards[x][field1]")["status"] in ("pending", "needs_input")  # "how many months" isn't a term list
    assert by_key(r, "cards[x][field5]")["value"] == "No"
    assert by_key(r, "resume")["source"] == "profile/resumes/software.pdf"  # no fintech resume: the general SWE one


def test_plan_starts_prep_in_the_background(me, conn, monkeypatch):
    started = []
    jobs = ext.PrepJobs(me)
    monkeypatch.setattr(jobs, "start", lambda role: started.append(role["id"]) or True)
    r = ext.plan(me, conn, roles.get_role(conn, "gh"), GREENHOUSE_FIELDS[:1], jobs)
    assert started == ["gh"] and r["prep_state"] == "running"


# --- files and submissions ------------------------------------------------------------------------------------

def test_file_endpoint_serves_only_profile_documents(me, conn):
    c = api_client(me)
    r = c.get("/api/ext/file/resume", params={"role_id": "gh"})
    assert r.status_code == 200 and r.content == b"%PDF-1.4 software resume"
    assert r.headers["content-type"] == "application/pdf" and "Test%20Person%20Resume.pdf" in r.headers["content-disposition"]
    assert c.get("/api/ext/file/transcript").status_code == 404
    assert c.get("/api/ext/file/..%2F..%2Fconfig").status_code == 404
    prof = profile.load_profile(me)
    prof["documents"]["transcript"] = "profile/../../config.yaml"
    profile.save_profile(me, prof)
    assert c.get("/api/ext/file/transcript").status_code == 404  # never outside profile/


def test_submitted_logs_the_application_with_what_was_sent(me, conn):
    c = api_client(me)
    values = [{"key": "first_name", "label": "First Name", "value": "Test", "source": "contact.first_name"},
              {"key": "question_99", "label": "Why Together?*", "value": "Because of open models.", "source": "draft"},
              {"key": "phone", "label": "Phone", "value": ""}]
    app = c.post("/api/ext/submitted", json={"role_id": "gh", "values": values, "url": GH_URL + "/confirmation"}).json()
    assert app["status"] == "Applied" and app["resume_version"] == "SWE resume" and app["answers_saved"] == 2
    again = c.post("/api/ext/submitted", json={"role_id": "gh", "values": values, "url": GH_URL}).json()
    assert again["id"] == app["id"]  # one application per role
    assert [a["label"] for a in ext.submitted_answers(conn, app["id"])] == ["First Name", "Why Together?"]
    assert c.post("/api/ext/submitted", json={"role_id": "nope", "values": []}).status_code == 404


# --- Phase 11: Workday ---------------------------------------------------------------------------------------

WD_APPLY = ("https://jj.wd5.myworkdayjobs.com/en-US/JJ/job/Cincinnati%2C-Ohio%2C-United-States-of-America/"
            "Quality-Data-Science-Co-Op---Summer-2027_R-103629/apply/applyManually")


def test_workday_apply_pages_match_their_posting():
    posting = "https://jj.wd5.myworkdayjobs.com/JJ/job/Cincinnati-Ohio-United-States-of-America/Quality-Data-Science-Co-Op---Summer-2027_R-103629"
    assert ext.ats_ids(WD_APPLY) == ext.ats_ids(posting) == {("workday", "r-103629")}


def test_workday_accounts_are_names_only(project, conn):
    c = api_client(project)
    r = c.post("/api/ext/workday-account", json={"url": WD_APPLY, "company": "Johnson & Johnson"}).json()
    assert r == {"host": "jj.wd5.myworkdayjobs.com", "tenant": "JJ", "company": "Johnson & Johnson"}
    c.post("/api/ext/workday-account", json={"url": WD_APPLY, "company": None})
    accounts = c.get("/api/workday-accounts").json()["accounts"]
    assert len(accounts) == 1 and accounts[0]["company"] == "Johnson & Johnson"
    assert set(accounts[0]) == {"host", "tenant", "company", "first_seen", "last_seen"}
    assert c.post("/api/ext/workday-account", json={"url": "https://evil.example/x"}).status_code == 400


def test_captures_go_to_gitignored_logs(project):
    r = api_client(project).post("/api/ext/capture", json={"url": WD_APPLY, "html": "<form></form>"}).json()
    assert r["saved"].startswith("logs/captures/jj.wd5.myworkdayjobs.com-") and r["saved"].endswith(".html")
