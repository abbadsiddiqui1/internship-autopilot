"""Prep acceptance (SPEC §12 Phase 6) against saved live fixtures, with the Claude layer mocked."""
import json
from pathlib import Path

import pytest

from internship_autopilot import prep, profile
from internship_autopilot.prep import Posting, parse_greenhouse, parse_lever_apply, run_prep

FIX = Path(__file__).parent / "fixtures" / "prep"
GH_JOB = json.loads((FIX / "greenhouse_job.json").read_text())["data"]
WHY_US = {"required": True, "label": "Why do you want to intern at Muon Space? (max 500 characters)", "description": None,
          "fields": [{"name": "question_why", "type": "textarea", "values": []}]}
ROLE = {"id": "r-muon", "company": "Muon Space", "title": "Ground Software Engineer Intern",
        "url": "https://job-boards.greenhouse.io/muonspace/jobs/5266679007", "system": "Greenhouse"}

# A fictional test person; phone deliberately missing.
PROFILE = {
    "contact": {"first_name": "Test", "last_name": "Person", "email": "test.person@example.com", "city": "Austin",
                "state": "TX", "linkedin": "https://linkedin.com/in/test-person"},
    "education": {"school": "Example State University", "degree": "B.S.", "major": "Computer Science",
                  "class_standing": "Junior", "graduation_month": "May", "graduation_year": "2028", "gpa": "3.7",
                  "gpa_scale": "4.0"},
    "eligibility": {"authorized_to_work_us": True, "needs_sponsorship_now": False, "needs_sponsorship_future": False,
                    "us_person_status": "US Citizen", "age_18_or_over": True, "onsite_ok": True},
    "experience": [{"company": "Campus Lab", "title": "Research Assistant",
                    "bullets": ["Built a telemetry dashboard in Python", "Wrote C++ drivers for a sensor board",
                                "Led a 3-person team"]}],
    "preferences": {"tech_interests": ["Backend Development", "Embedded"]},
}
ANSWERS = {"why_company": "I like teams that ship hardware and software together; space excites me."}


class FakeLLM:
    model = "fake-sonnet"

    def __init__(self, answer="x" * 2000):
        self.answer, self.calls = answer, []

    def extract_facts(self, company, texts):
        return [{"fact": "Muon builds satellite constellations for climate data", "source": texts[0][0]},
                {"fact": "Ground software interns build mission operations tools", "source": texts[0][0]}]

    def classify(self, question, keys):
        return None

    def draft(self, request):
        self.calls.append(request)
        return {"answer": self.answer, "used_fact_ids": [0]}

    def pick_bullets(self, job, bullets):
        return [1, 0, 99]

    def keywords(self, job):
        return ["Python", "Kubernetes", "C++"]


@pytest.fixture
def me(project):
    profile.save_profile(project, PROFILE)
    profile.save_answers(project, ANSWERS)
    return project


def gh_posting(extra=()):
    job = {**GH_JOB, "questions": [*GH_JOB["questions"], *extra]}
    return Posting("greenhouse", parse_greenhouse(job), prep.html_to_text(GH_JOB["content"]), ROLE["url"])


def by_label(result, start):
    return next(a for a in result["answers"] if a["label"].startswith(start))


def test_every_required_greenhouse_question_appears(me, conn):
    result = run_prep(me, conn, ROLE, gh_posting([WHY_US]), FakeLLM("ok"))
    labels = {a["label"] for a in result["answers"]}
    required = {q["label"].strip() for q in GH_JOB["questions"] if q["required"]} | {WHY_US["label"]}
    assert required <= labels
    assert {"VeteranStatus", "Race", "Gender"} <= labels  # compliance block too


def test_eligibility_and_standard_answers_are_copied_from_profile(me, conn):
    result = run_prep(me, conn, ROLE, gh_posting(), FakeLLM("ok"))
    assert by_label(result, "First Name")["value"] == "Test"
    assert by_label(result, "Email")["value"] == "test.person@example.com"
    assert by_label(result, "Please provide your permanent address")["value"] == "Austin, TX"  # not "relocation"
    onsite = by_label(result, "Please confirm you are willing to be on-site")
    assert (onsite["value"], onsite["kind"]) == ("Yes", "standard")
    export = by_label(result, "U.S. Export Control")
    assert (export["value"], export["eligibility"]) == ("US Citizen", True)
    grad = by_label(result, "Anticipated Graduation Date")
    assert (grad["value"], grad["eligibility"]) == ("May 2028", True)
    assert by_label(result, "Gender")["value"] == "Decline To Self Identify"  # blank EEO = decline
    assert "draft" not in by_label(result, "U.S. Export Control")  # never drafted


def test_missing_fact_yields_needs_your_input(me, conn):
    result = run_prep(me, conn, ROLE, gh_posting(), FakeLLM("ok"))
    phone = by_label(result, "Phone")
    assert phone["value"].startswith("[NEEDS YOUR INPUT:") and "contact.phone" in phone["value"]
    assert "contact.phone" in result["missing"]


def test_no_draft_exceeds_its_limit_and_drafts_are_marked_review(me, conn):
    llm = FakeLLM("This is a sentence about Muon. " * 80)  # ~2,500 chars, twice
    result = run_prep(me, conn, ROLE, gh_posting([WHY_US]), llm)
    why = by_label(result, "Why do you want to intern")
    assert why["limit"] == 500 and len(why["draft"]) <= 500 and why["draft"].endswith(".")
    assert why["review"] is True
    assert (why["kind"], why["answer_key"]) == ("known", "why_company")
    assert why["used_facts"][0]["fact"].startswith("Muon builds")
    assert llm.calls[0]["saved_answer"] == ANSWERS["why_company"]  # tailored from the saved answer
    assert len(llm.calls) == 2 and llm.calls[1]["too_long"] > 500  # asked once to shorten
    assert all(len(a["draft"]) <= a["limit"] for a in result["answers"] if a.get("draft"))


def test_needs_input_in_a_draft_is_collected(me, conn):
    result = run_prep(me, conn, ROLE, gh_posting([WHY_US]),
                      FakeLLM("I want to work on ground software. [NEEDS YOUR INPUT: a project with satellites]"))
    assert "a project with satellites" in result["missing"]


def test_resume_bullets_are_selected_verbatim_and_keywords_missing(me, conn):
    result = run_prep(me, conn, ROLE, gh_posting(), FakeLLM("ok"))
    assert result["resume_bullets"] == ["Wrote C++ drivers for a sensor board", "Built a telemetry dashboard in Python"]
    assert result["missing_keywords"] == ["Kubernetes"]


def test_similar_to_a_submitted_draft_is_flagged(me, conn):
    text = "I want to build ground software for satellites because I love space and systems."
    run_prep(me, conn, ROLE, gh_posting([WHY_US]), FakeLLM(text))
    conn.execute("INSERT INTO applications (role_id, company, title, status) VALUES ('r-muon', 'Muon Space', 'x', 'Applied')")
    other = {**ROLE, "id": "r-other", "company": "Other Orbit"}
    result = run_prep(me, conn, other, gh_posting([WHY_US]), FakeLLM(text.replace("love", "really love")))
    flag = by_label(result, "Why do you want to intern")["similar"]
    assert flag and flag["company"] == "Muon Space" and flag["ratio"] > 0.6


def test_without_api_key_standard_answers_still_work(me, conn):
    result = run_prep(me, conn, ROLE, gh_posting([WHY_US]), None)
    why = by_label(result, "Why do you want to intern")
    assert why["draft"] is None and "ANTHROPIC_API_KEY" in why["status"]
    assert by_label(result, "First Name")["value"] == "Test"
    assert prep.load_prep(conn, "r-muon")["answers"]


@pytest.mark.skipif(not (FIX / "lever_apply.html").exists(),
                    reason="saved Lever page not in the repo; recreate it with scripts/capture_prep_fixtures.py")
def test_lever_apply_form(me, conn):
    questions = parse_lever_apply((FIX / "lever_apply.html").read_text())
    role = {**ROLE, "id": "r-lever", "company": "Rhombus", "system": "Lever"}
    result = run_prep(me, conn, role, Posting("lever", questions, "Build backend services in Go.", "https://x"), FakeLLM("ok"))
    assert len(result["answers"]) == len(questions) == 18
    assert by_label(result, "Full name")["value"] == "Test Person"
    assert by_label(result, "What is your GPA?")["value"] == "3.6 - 4.0"
    assert by_label(result, "What is your expected graduation date?")["value"] == "Spring 2028"
    assert by_label(result, "What year are you currently in?")["value"] == "3rd Year Undergrad (Junior)"
    assert by_label(result, "Are you available to work full-time, onsite")["value"] == "Yes"
    assert by_label(result, "What is your area of interest?")["value"] == "Backend Development, Embedded Development"
    # school isn't in this Australian list: never guessed
    assert by_label(result, "Which university/college")["value"].startswith("[NEEDS YOUR INPUT:")


def test_greenhouse_ids():
    assert prep.greenhouse_ids("https://job-boards.greenhouse.io/muonspace/jobs/5266679007") == ("muonspace", "5266679007")
    assert prep.greenhouse_ids("https://boards.greenhouse.io/embed/job_app?for=acme&token=123") == ("acme", "123")
    assert prep.greenhouse_ids("https://acme.com/careers?gh_jid=42") == (None, "42")


def test_limits():
    assert prep.limits("Tell us why (max 1,500 characters)") == (1500, None)
    assert prep.limits("In 150 words or fewer") == (None, 150)
    assert prep.enforce_limit("One. Two. Three is long.", 10, None) == "One. Two."


def test_resume_variant_follows_role_category(project, conn):
    prof = {**PROFILE, "documents": {"resume": "profile/resume.pdf",
                                     "resumes": {"software": "profile/resumes/software.pdf", "ai_ml": "profile/resumes/ai_ml.pdf"}},
            "experience": [{"company": "Campus Lab", "bullets": ["Wrote C++ drivers"], "in_resumes": ["software"]},
                           {"company": "ML Club", "bullets": ["Trained a vision model"], "in_resumes": ["ai_ml"]}]}
    profile.save_profile(project, prof)
    profile.save_answers(project, ANSWERS)
    swe = {**ROLE, "category": "Software Engineering"}
    r = run_prep(project, conn, swe, gh_posting(), FakeLLM("ok"))
    assert by_label(r, "Resume/CV")["value"] == "Upload profile/resumes/software.pdf (SWE resume)"
    assert r["resume"]["variant"] == "software"
    assert r["resume_bullets"] == ["Wrote C++ drivers"]  # only bullets on the software resume

    ml = {**ROLE, "id": "r-ml", "category": "Data Science, AI & Machine Learning"}
    r = run_prep(project, conn, ml, gh_posting(), FakeLLM("ok"))
    assert by_label(r, "Resume/CV")["value"].startswith("Upload profile/resumes/ai_ml.pdf")
    assert r["resume_bullets"] == ["Trained a vision model"]

    quant = {**ROLE, "id": "r-q", "category": "Quantitative Finance"}  # no fintech resume: the general SWE one
    r = run_prep(project, conn, quant, gh_posting(), FakeLLM("ok"))
    assert by_label(r, "Resume/CV")["value"] == "Upload profile/resumes/software.pdf (SWE resume)"
    assert "no Fintech / Banks resume uploaded" in r["resume"]["reason"]

    profile.save_profile(project, {**prof, "documents": {"resume": "profile/resume.pdf"}})  # only a default
    r = run_prep(project, conn, {**quant, "id": "r-q2"}, gh_posting(), FakeLLM("ok"))
    assert by_label(r, "Resume/CV")["value"] == "Upload profile/resume.pdf (Default resume)"


def test_application_records_resume_version(upstream, project, conn):

    from internship_autopilot.sync import run_sync

    from .conftest import NOW, api_client, listing

    profile.save_profile(project, {**PROFILE, "documents": {"resumes": {"software": "profile/resumes/software.pdf"}}})
    upstream.publish([listing("swe-role")], readme_count=1)
    run_sync(project, conn, now=NOW)
    app = api_client(project).post("/api/applications", json={"role_id": "swe-role"}).json()
    assert app["resume_version"] == "SWE resume"


def test_email_address_is_the_email_not_the_location():
    prof = {**PROFILE}
    for label in ("Email Address", "E-mail address", "Email"):
        q = prep.Question("e", label, True, "text")
        key = prep.standard_key(q)
        assert key == "contact.email", label
        assert prep.standard_answer(key, q, prof, {})["value"] == "test.person@example.com"
    assert prep.standard_key(prep.Question("a", "Please provide your permanent address", True, "text")) == "location"


def test_state_and_country_options_match_however_the_form_spells_them():
    prof = {"contact": {"state": "TX", "country": "United States"}}
    state = prep.Question("s", "State", True, "select", ["Tennessee", "Texas", "Utah"])
    assert prep.standard_answer("contact.state", state, prof, {})["value"] == "Texas"
    country = prep.Question("c", "Country", True, "select",
                            ["United Kingdom", "United States of America", "United States Minor Outlying Islands"])
    assert prep.standard_answer("contact.country", country, prof, {})["value"] == "United States of America"
    assert prep.standard_key(prep.Question("c", "Country of residence", True, "select")) == "contact.country"
    assert prep.standard_key(country) == "contact.country"
    ny = prep.Question("s", "State", True, "select", ["NY", "TX"])
    assert prep.standard_answer("contact.state", ny, {"contact": {"state": "New York"}}, {})["value"] == "NY"


def test_portfolio_questions_get_the_github_link_when_there_is_no_portfolio():
    q = prep.Question(id="q", label="Portfolio URL", required=False, type="text")
    prof = {"contact": {"github": "https://github.com/test-person", "portfolio": ""}}
    a = prep.standard_answer("contact.portfolio", q, prof, {})
    assert (a["value"], a["source"]) == ("https://github.com/test-person", "contact.github")
    prof["contact"]["portfolio"] = "https://test-person.dev"
    assert prep.standard_answer("contact.portfolio", q, prof, {})["value"] == "https://test-person.dev"


def test_a_company_site_that_draws_its_own_greenhouse_form_applies_on_greenhouses_copy():
    role = {"company": "Nintendo", "url": "https://careers.nintendo.com/?gh_jid=4469778009"}
    assert prep.greenhouse_token_guesses(role)[0] == "nintendo"
    role = {"company": "Waymo", "url": "https://careers.withwaymo.com/jobs?gh_jid=1"}
    assert "waymo" in prep.greenhouse_token_guesses(role)


def test_accented_labels_match_like_plain_ones():
    q = prep.Question(id="q", label="Résumé", required=True, type="file")
    assert prep.standard_key(q) == "documents.resume"


@pytest.mark.parametrize("label", ["Zip", "Zip Code", "Zip/Postal Code", "ZIP code *", "Postal Code"])
def test_zip_code_labels(label):
    assert prep.standard_key(prep.Question(id="q", label=label, required=True, type="text")) == "contact.postal_code"


@pytest.mark.parametrize("label", ["How did you hear about this role?", "How did you hear about us?",
                                   "How did you learn about this opportunity?", "Where did you hear about this job?"])
def test_how_heard_labels(label):
    assert prep.standard_key(prep.Question(id="q", label=label, required=True, type="text")) == "answers.how_heard"
