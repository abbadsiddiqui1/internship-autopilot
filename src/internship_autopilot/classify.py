"""Which application system a link uses, and which section (tier) that puts the role in (SPEC §5)."""
import json
import re
import sqlite3
from typing import Any
from urllib.parse import urlparse

from .config import Config

# Link host (or a parent domain of it) -> system.
HOST_SYSTEMS: dict[str, str] = {
    "greenhouse.io": "Greenhouse",
    "grnh.se": "Greenhouse",
    "lever.co": "Lever",
    "ashbyhq.com": "Ashby",
    "myworkdayjobs.com": "Workday",
    "myworkdaysite.com": "Workday",
    "workday.com": "Workday",
    "icims.com": "iCIMS",
    "smartrecruiters.com": "SmartRecruiters",
    "taleo.net": "Taleo",
    "oraclecloud.com": "Oracle Cloud",
    "jobvite.com": "Jobvite",
    "bamboohr.com": "BambooHR",
    "workable.com": "Workable",
    "eightfold.ai": "Eightfold",
    "avature.net": "Avature",
    "rippling.com": "Rippling",
    "dayforcehcm.com": "Dayforce",
    "ultipro.com": "UKG",
    "ukg.net": "UKG",
    "paylocity.com": "Paylocity",
    "adp.com": "ADP",
    "jazzhr.com": "JazzHR",
    "applytojob.com": "JazzHR",
    "recruitee.com": "Recruitee",
    "teamtailor.com": "Teamtailor",
    "breezy.hr": "Breezy",
    "pinpointhq.com": "Pinpoint",
    "jibeapply.com": "Jibe",
    "phenompeople.com": "Phenom",
    "brassring.com": "BrassRing",
    "simplify.jobs": "Simplify",
}
COMPANY_SITE = "Company site"

REASON_EASY = "One page, no account, resume upload fills most fields"
REASON_ACCOUNT = "Usually needs an account and a multi-step form"
REASON_COMPANY = "Company's own careers site; effort varies"


def system_of(url: str) -> str:
    u = url.strip().lower()
    host = (urlparse(u).hostname or "").removeprefix("www.")
    parts = host.split(".")
    for i in range(len(parts) - 1):
        if (system := HOST_SYSTEMS.get(".".join(parts[i:]))) is not None:
            return system
    if "successfactors" in u:
        return "SuccessFactors"
    # Company-hosted pages that embed a Greenhouse form
    if "gh_jid=" in u or "greenhouse" in host:
        return "Greenhouse"
    return COMPANY_SITE


def tier_of(system: str, cfg: Config) -> tuple[str, str]:
    """(tier, tier_reason). Systems not in the Easy apply list go to Everything else."""
    if system in cfg.easy_systems:
        return "Easy apply", REASON_EASY
    if system == COMPANY_SITE:
        return "Everything else", REASON_COMPANY
    return "Everything else", REASON_ACCOUNT


def classify(url: str, cfg: Config) -> tuple[str, str, str]:
    system = system_of(url)
    return (system, *tier_of(system, cfg))


# A required question asking for a video or a project made for the application (a YouTube "Creative
# Project", a Loom video, a take-home) is real work, not a quick apply: the role moves to Everything else.
EXTRA_WORK = re.compile(r"youtube|\bloom\b|\bvideos?\b|creative project|take[- ]home|record (a |yourself)", re.I)
EXTRA_WORK_TYPES = {"text", "textarea", "file"}


def extra_work(questions: list[dict[str, Any]]) -> str | None:
    """tier_reason for a form that asks for extra work, or None."""
    for q in questions:
        text = f"{q.get('label') or ''} {q.get('description') or ''}"
        if q.get("required") and q.get("type") in EXTRA_WORK_TYPES and EXTRA_WORK.search(text):
            label = " ".join(str(q.get("label") or "").split())
            return f"Asks for extra work: “{label[:90]}{'…' if len(label) > 90 else ''}”"
    return None


def extra_work_roles(conn: sqlite3.Connection) -> dict[str, str]:
    """{role_id: tier_reason} for prepared roles whose form asks for extra work."""
    out = {}
    for rid, qs in conn.execute("SELECT role_id, questions_json FROM prep"):
        if reason := extra_work(json.loads(qs or "[]")):
            out[rid] = reason
    return out


def demote(conn: sqlite3.Connection, role_id: str, reason: str) -> None:
    conn.execute("UPDATE roles SET tier = 'Everything else', tier_reason = ? WHERE id = ?", (reason, role_id))
