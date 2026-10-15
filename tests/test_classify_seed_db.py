import shutil
from pathlib import Path

import pytest

from internship_autopilot.classify import classify, system_of
from internship_autopilot.config import CONFIG_PATH, load_config
from internship_autopilot.db import connect
from internship_autopilot.seed import import_seed
from internship_autopilot.simplify import SyncError


@pytest.mark.parametrize("url, system", [
    ("https://job-boards.greenhouse.io/acme/jobs/1", "Greenhouse"),
    ("https://boards.greenhouse.io/embed/job_app?for=acme", "Greenhouse"),
    ("https://acme.com/careers/job?gh_jid=123", "Greenhouse"),
    ("https://grnh.se/abc123", "Greenhouse"),
    ("https://jobs.lever.co/acme/1", "Lever"),
    ("https://jobs.ashbyhq.com/acme/1/application", "Ashby"),
    ("https://acme.wd5.myworkdayjobs.com/en-US/careers/job/1", "Workday"),
    ("https://careers-acme.icims.com/jobs/1", "iCIMS"),
    ("https://jobs.smartrecruiters.com/Acme/1", "SmartRecruiters"),
    ("https://acme.fa.us2.oraclecloud.com/hcmUI/CandidateExperience", "Oracle Cloud"),
    ("https://career4.successfactors.com/sfcareer/jobreqcareer?company=acme", "SuccessFactors"),
    ("https://acme.pinpointhq.com/postings/1", "Pinpoint"),
    ("https://clever.com/careers", "Company site"),  # not lever.co
    ("https://www.acme.com/careers/1", "Company site"),
])
def test_system_of(url, system):
    assert system_of(url) == system


def test_tiers_follow_config():
    cfg = load_config()
    assert classify("https://jobs.lever.co/acme/1", cfg)[1:] == (
        "Easy apply", "One page, no account, resume upload fills most fields")
    assert classify("https://acme.wd1.myworkdayjobs.com/x", cfg)[1] == "Everything else"
    assert classify("https://acme.com/jobs", cfg)[2] == "Company's own careers site; effort varies"


def test_migrations_apply_once(tmp_path):
    path = tmp_path / "x.db"
    conn = connect(path)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(list((Path(__file__).parents[1] / "src/internship_autopilot/migrations").glob("*.sql")))
    conn.close()
    conn = connect(path)  # second connect is a no-op
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"roles", "role_state", "applications", "application_events", "companies", "link_checks",
            "role_events", "runs", "prep", "ats_cache"} <= tables


def test_seed_import(tmp_path):
    root = tmp_path / "p"
    (root / "data").mkdir(parents=True)
    for f in ("roles_summer2027.json", "roles_easy_apply.csv", "roles_everything_else.csv",
              "easy_application_companies.json", "easy_application_companies.csv"):
        shutil.copy(CONFIG_PATH.parent / "data" / f, root / "data" / f)
    shutil.copy(CONFIG_PATH, root / "config.yaml")
    cfg = load_config(root / "config.yaml")
    conn = connect(cfg.path("database"))
    assert import_seed(cfg, conn) == {"roles": 1892, "companies": 417}
    tiers = dict(conn.execute("SELECT tier, COUNT(*) FROM roles GROUP BY tier").fetchall())
    assert tiers == {"Easy apply": 490, "Everything else": 1402}
    assert conn.execute("SELECT SUM(on_easy_list) FROM roles").fetchone()[0] == 59
    statuses = dict(conn.execute("SELECT link_status, COUNT(*) FROM companies GROUP BY 1").fetchall())
    assert statuses["Works"] == 101 and statuses["Company gone"] == 34
    with pytest.raises(SyncError, match="only for first launch"):
        import_seed(cfg, conn)
