"""Fixtures: a throwaway upstream git repo shaped like SimplifyJobs/Summer2027-Internships, a project
folder whose sources/ clone tracks it, and a config pointing at both. Nothing touches the real sources/."""
import json
import shutil
import subprocess
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import yaml

from internship_autopilot.config import CONFIG_PATH, Config, load_config
from internship_autopilot.db import connect

NOW = datetime.now(UTC)
# Recent enough that a listing posted exactly then isn't also stale, so the date rule is tested alone.
EARLIEST = int((NOW - timedelta(days=10)).timestamp())

UPSTREAM_CODE = {
    "list_updater/constants.py": (
        "NON_SIMPLIFY_INACTIVE_THRESHOLD_MONTHS = 2\n"
        "SIMPLIFY_INACTIVE_THRESHOLD_MONTHS = 2\n\n"
        'BLOCKED_COMPANIES: set[str] = {\n    "https://simplify.jobs/c/Jerry",\n}\n'
    ),
    "list_updater/commands.py": (
        "def cmd_readme_update():\n"
        f'    summer_2027_listings = filter_summer(listings, "2027", earliest_date={EARLIEST})\n'
    ),
    "list_updater/category.py": (
        "def ensure_categories(listings):\n"
        "    category_mapping = {\n"
        '        "Software": "Software Engineering",\n'
        '        "Product": "Product Management",\n'
        '        "AI/ML/Data": "Data Science, AI & Machine Learning",\n'
        '        "Quant": "Quantitative Finance",\n'
        '        "Hardware": "Hardware Engineering",\n'
        "    }\n"
    ),
}


def listing(lid: str | None = None, *, company: str = "Acme", title: str = "Software Engineer Intern",
            url: str = "https://job-boards.greenhouse.io/acme/jobs/1", days_ago: float = 5, active: bool = True,
            visible: bool = True, terms: tuple[str, ...] = ("Summer 2027",), source: str = "Simplify",
            category: str | None = "Software", company_url: str | None = None, **extra) -> dict:
    posted = int((NOW - timedelta(days=days_ago)).timestamp())
    return {
        "id": lid or str(uuid.uuid4()),
        "company_name": company,
        "title": title,
        "url": url,
        "company_url": company_url or f"https://simplify.jobs/c/{company}",
        "locations": ["New York, NY"],
        "terms": list(terms),
        "category": category,
        "degrees": ["Bachelor's"],
        "sponsorship": "Other",
        "active": active,
        "is_visible": visible,
        "date_posted": posted,
        "date_updated": posted,
        "source": source,
        **extra,
    }


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


class Upstream:
    """The 'SimplifyJobs' repo. publish() mimics its two commits: listings, then README rebuild."""

    def __init__(self, path: Path):
        self.path = path
        path.mkdir(parents=True)
        _git(path, "init", "-q", "-b", "dev")
        for rel, text in UPSTREAM_CODE.items():
            (path / rel).parent.mkdir(parents=True, exist_ok=True)
            (path / rel).write_text(text)
        self.publish([], readme_count=0)

    def set_earliest(self, ts: int) -> None:
        """Change upstream's earliest_date (committed with the next publish)."""
        f = self.path / "list_updater/commands.py"
        f.write_text(f.read_text().replace(f"earliest_date={EARLIEST}", f"earliest_date={ts}"))

    def publish(self, listings: list[dict], readme_count: int | None = None) -> None:
        f = self.path / ".github/scripts/listings.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(listings, indent=4))
        _git(self.path, "add", "-A")
        _git(self.path, "commit", "-q", "--allow-empty", "-m", "Updating listings.json with postings from Simplify")
        if readme_count is not None:
            (self.path / "README.md").write_text(
                f"# Summer 2027 Tech Internships\n\n### Browse {readme_count} Internship Roles by Category\n\n---\n")
            _git(self.path, "add", "-A")
            # Upstream stamps the message with its local (Pacific) build time.
            stamp = datetime.now(ZoneInfo("America/Los_Angeles")).strftime("%B %d, %Y %H:%M:%S")
            _git(self.path, "commit", "-q", "--allow-empty", "-m", f"Updating READMEs at {stamp}")


@pytest.fixture(autouse=True)
def _hermetic_git(monkeypatch, tmp_path):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for k in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{k}_NAME", "test")
        monkeypatch.setenv(f"GIT_{k}_EMAIL", "test@example.com")


@pytest.fixture
def upstream(tmp_path) -> Upstream:
    return Upstream(tmp_path / "upstream")


@pytest.fixture
def project(tmp_path, upstream) -> Config:
    root = tmp_path / "project"
    clone = root / "sources/Summer2027-Internships"
    clone.parent.mkdir(parents=True)
    subprocess.run(["git", "clone", "-q", str(upstream.path), str(clone)], check=True)
    _git(clone, "remote", "add", "upstream", str(upstream.path))
    raw = yaml.safe_load(CONFIG_PATH.read_text())
    raw["seed_dir"] = "no-seed"  # tests start from an empty database unless they copy seed files in
    (root / "data").mkdir()
    shutil.copy(CONFIG_PATH.parent / "data/successors.yaml", root / "data/successors.yaml")
    (root / "config.yaml").write_text(yaml.safe_dump(raw))
    return load_config(root / "config.yaml")


@pytest.fixture
def conn(project):
    c = connect(project.path("database"))
    yield c
    c.close()


def api_client(cfg):
    """A TestClient that sends the app's token, like the web UI's cookie (SPEC §15.2)."""
    from fastapi.testclient import TestClient

    from internship_autopilot import auth
    from internship_autopilot.server import create_app

    return TestClient(create_app(cfg), headers={auth.HEADER: auth.load_token(cfg)})
