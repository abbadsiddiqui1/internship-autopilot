"""Phase 7 resume variants: one resume per role type, built only from the profile's own words."""
import re
from html import unescape

import pytest

from internship_autopilot import ext, profile, resumes

from .conftest import api_client, listing

BULLETS = {
    "kv": ["Implemented Raft consensus in Java & gRPC.", "Benchmarked 5,597 reads/sec at 3.2 ms p50."],
    "ml": ["Trained a <small> model on 10k images."],
    "job": ["Processed point-of-sale transactions."],
    "club": ["Raised $2,500 for charity."],
}


@pytest.fixture
def prof(project):
    p = profile.load_profile(project)
    p["contact"].update(first_name="Test", last_name="Person", email="test@example.com", phone="(512) 555-0100",
                        city="Austin", state="Texas", github="https://github.com/test-person")
    p["education"].update(school="State University", degree="Bachelor of Science", major="Computer Science",
                          graduation_month="05", graduation_year="2029",
                          other=["Central High School | High School Diploma | June 2025"])
    p["projects"] = [
        {"name": "KV Store", "tech": "Java 21, gRPC", "link": "github.com/test-person/kv", "bullets": BULLETS["kv"], "in_resumes": []},
        {"name": "Image Classifier", "bullets": BULLETS["ml"], "in_resumes": ["ai_ml"]},
    ]
    p["experience"] = [
        {"company": "Chess Club", "title": "President", "start": "2025", "end": "Present", "section": "Leadership",
         "bullets": BULLETS["club"], "in_resumes": []},
        {"company": "Grocer", "title": "Cashier", "start": "2024", "end": "2025", "bullets": BULLETS["job"], "in_resumes": []},
    ]
    p["skills"] = {"tools": ["Git"], "languages": ["Java", "Python"]}
    profile.save_profile(project, p)
    return p


def text_of(page: str) -> str:
    return unescape(re.sub(r"<[^>]+>", " ", page.split("<body>")[1]))


def test_each_variant_shows_its_own_entries_and_copies_the_profile_word_for_word(project, prof):
    sw = resumes.render_html(prof, "software")
    ml = resumes.render_html(prof, "ai_ml")
    assert "Image Classifier" not in sw and "Image Classifier" in ml
    for b in BULLETS["kv"] + BULLETS["job"] + BULLETS["club"]:
        assert f"<li>{b.replace('&', '&amp;')}</li>" in sw  # exactly as written, escaped for HTML
    assert "&lt;small&gt;" in ml  # never markup from the profile
    # Every bullet on the page is one of the profile's bullets: nothing reworded or added.
    profile_bullets = {b for bs in BULLETS.values() for b in bs}
    assert {unescape(li) for li in re.findall(r"<li>(.*?)</li>", ml)} <= profile_bullets
    t = text_of(sw)
    assert "Austin, TX" in t and "github.com/test-person" in t and "Expected May 2029" in t
    assert "Central High School" in t and "June 2025" in t
    # Sections in the default order; experience split by its `section`; skills in the usual resume order.
    heads = re.findall(r"<h2>(.*?)</h2>", sw)
    assert heads == ["Education", "Technical Skills", "Projects", "Leadership", "Work Experience"]
    assert t.index("Languages") < t.index("Tools/Platforms")
    assert 'href="https://github.com/test-person/kv"' in sw


def test_layout_reorders_sections_hides_bullets_and_toggles_entries(project, prof):
    resumes.set_layout(project, "software", {
        "order": ["education", "experience", "projects", "skills"],
        "hide": [BULLETS["kv"][1]],
        "entries": {"experience": {"1": False}, "projects": {"1": True}},
    })
    p = profile.load_profile(project)
    page = resumes.render_html(p, "software")
    assert re.findall(r"<h2>(.*?)</h2>", page) == ["Education", "Leadership", "Projects", "Technical Skills"]
    assert BULLETS["kv"][1] not in unescape(page) and BULLETS["kv"][0] in unescape(page)
    assert "Grocer" not in page and "Image Classifier" in page
    # Hiding an entry that was on every resume keeps it on all the others; other variants are unchanged.
    assert set(p["experience"][1]["in_resumes"]) == set(profile.RESUME_VARIANTS) - {"software"}
    assert p["projects"][1]["in_resumes"] == ["ai_ml", "software"]
    assert "Grocer" in resumes.render_html(p, "fintech") and BULLETS["kv"][1] in unescape(resumes.render_html(p, "fintech"))
    # Taking an entry off its only resume doesn't turn it back into "every resume".
    resumes.set_layout(project, "ai_ml", {"entries": {"projects": {"1": False}}})
    resumes.set_layout(project, "software", {"entries": {"projects": {"1": False}}})
    p = profile.load_profile(project)
    assert p["projects"][1]["in_resumes"] == ["default"]
    assert "Image Classifier" not in resumes.render_html(p, "ai_ml")
    with pytest.raises(resumes.ResumeError):
        resumes.set_layout(project, "software", {"order": ["education", "skills"]})
    with pytest.raises(resumes.ResumeError):
        resumes.set_layout(project, "nope", {})


needs_chrome = pytest.mark.skipif(not any(__import__("shutil").which(c) or __import__("os").path.exists(c)
                                          for c in resumes.CHROME_PATHS), reason="no Chrome to print PDFs")


@needs_chrome
def test_build_use_and_rebuild_after_a_profile_edit(project, prof, conn, upstream):
    from internship_autopilot.sync import run_sync
    upstream.publish([listing("r1", category="Software Engineering")], readme_count=1)
    run_sync(project, conn)
    c = api_client(project)
    v = {x["variant"]: x for x in c.get("/api/resumes").json()["variants"]}
    assert v["software"]["open_roles"] == 1 and v["software"]["generated"] is None and v["software"]["in_use"] == ""

    built = c.post("/api/resumes/software/build").json()["built"]
    assert built["pages"] == 1 and built["path"] == "profile/resumes/generated/software.pdf"
    pdf = c.get("/api/resumes/software/pdf")
    assert pdf.content.startswith(b"%PDF") and pdf.headers["content-type"] == "application/pdf"
    # Built but not used yet: applications still get whatever was there before.
    assert profile.resume_for(profile.load_profile(project), "Software Engineering")[1] == ""

    c.post("/api/resumes/software/use")
    p = profile.load_profile(project)
    assert profile.resume_for(p, "Software Engineering") == ("software", "profile/resumes/generated/software.pdf")
    assert ext.document_for(project, "resume", "Software Engineering") == resumes.out_path(project, "software").resolve()

    # Editing the profile makes it out of date; saving rebuilds the ones in use.
    before = resumes.generated(project, "software", p)["digest"]
    p["projects"][0]["bullets"] = [*BULLETS["kv"], "Added snapshotting."]
    saved = c.put("/api/profile", json={"profile": p}).json()
    assert saved["resumes_rebuilt"] == ["software"] and saved["resume_error"] is None
    g = resumes.generated(project, "software", profile.load_profile(project))
    assert g["digest"] != before and not g["stale"]


def test_pdf_and_bad_variants_404_or_400(project, prof):
    c = api_client(project)
    assert c.get("/api/resumes/software/pdf").status_code == 404
    assert c.get("/api/resumes/nope/pdf").status_code == 404
    assert c.put("/api/resumes/software", json={"order": ["skills"]}).status_code == 400


def test_page_count():
    assert resumes.page_count(b"%PDF /Type /Pages /Type /Page /Type/Page") == 2


ALL_SIX = {v: f"profile/resumes/{v}.pdf" for v in profile.RESUME_VARIANTS}


@pytest.mark.parametrize("title, company, category, want", [
    ("Software Engineer Intern", "Acme", "Software Engineering", "software"),
    ("Security Engineer Intern", "JPMorgan Chase & Co.", "Software Engineering", "security"),  # the job beats the company
    ("Identity and Access Management Intern", "Okta", "Software Engineering", "security"),
    ("Software Engineer Intern", "Goldman Sachs", "Software Engineering", "fintech"),
    ("Software Engineer Intern", "Midland States Bank", "Software Engineering", "fintech"),
    ("Quant Developer Intern", "Five Rings", "Quantitative Finance", "fintech"),
    ("Site Reliability Engineer Intern", "Datadog", "Software Engineering", "platform"),
    ("Software Engineer Intern - Cloud Infrastructure", "Acme", "Software Engineering", "platform"),
    ("Technical Product Manager Intern", "Acme", "Product Management", "product"),
    ("Technical Program Manager Intern", "Acme", "Software Engineering", "product"),
    ("Machine Learning Engineer Intern", "Stripe", "Data Science, AI & Machine Learning", "ai_ml"),
    ("Data Scientist Intern", "Acme", "Data Science, AI & Machine Learning", "ai_ml"),
    ("Software Engineer Intern", "Commonwealth Fusion Systems", "Software Engineering", "software"),  # not "wealth"
    ("Software Engineer Intern", "Great American Insurance Company", "Software Engineering", "software"),
    ("Software Engineering Intern", "Overland AI", "Software Engineering", "ai_ml"),  # an AI company
    ("Software Engineer Intern", "OpenAI", "Software Engineering", "ai_ml"),
    ("Security Engineer Intern", "Scale AI", "Software Engineering", "security"),  # the job still comes first
    ("Software Engineer Intern", "Airbnb", "Software Engineering", "software"),  # "ai" inside a word isn't AI
])
def test_the_chooser_picks_a_resume_from_title_then_company_then_category(title, company, category, want):
    role = {"title": title, "company": company, "category": category}
    c = profile.resume_choice({"documents": {"resumes": ALL_SIX}}, role)
    assert c["variant"] == want and c["path"] == f"profile/resumes/{want}.pdf" and c["reason"]


def test_missing_resume_types_fall_back_and_say_so():
    role = {"title": "Security Engineer Intern", "company": "Visa", "category": "Software Engineering"}
    only = lambda *vs: {"documents": {"resume": "profile/resume.pdf", "resumes": {v: ALL_SIX[v] for v in vs}}}  # noqa: E731
    assert profile.resume_choice(only("fintech", "software"), role)["variant"] == "fintech"  # next best: the company
    c = profile.resume_choice(only("software"), role)
    assert c["variant"] == "software" and "no Security & Identity resume uploaded" in c["reason"]
    c = profile.resume_choice(only(), role)
    assert (c["variant"], c["path"]) == ("default", "profile/resume.pdf")


def test_i_can_override_the_resume_for_one_role(upstream, project, conn):
    from internship_autopilot import ext
    from internship_autopilot.sync import run_sync

    from .conftest import NOW

    p = profile.load_profile(project)
    p["documents"]["resumes"] = dict(ALL_SIX)
    profile.save_profile(project, p)
    for v in ALL_SIX:
        (project.path("profile_dir") / "resumes").mkdir(parents=True, exist_ok=True)
        (project.path("profile_dir") / "resumes" / f"{v}.pdf").write_bytes(b"%PDF-1.4 " + v.encode())
    upstream.publish([listing("r1", company="Acme", title="Software Engineer Intern")], readme_count=1)
    run_sync(project, conn, now=NOW)
    c = api_client(project)
    assert ext.document_for(project, "resume", c.get("/api/roles").json()["roles"][0]).name == "software.pdf"
    role = c.patch("/api/roles/r1/state", json={"resume_variant": "platform"}).json()
    assert role["resume_variant"] == "platform"
    assert c.get("/api/ext/file/resume", params={"role_id": "r1"}).content == b"%PDF-1.4 platform"
    assert c.patch("/api/roles/r1/state", json={"resume_variant": "nope"}).status_code == 400
    c.patch("/api/roles/r1/state", json={"resume_variant": None})
    assert c.get("/api/ext/file/resume", params={"role_id": "r1"}).content == b"%PDF-1.4 software"
