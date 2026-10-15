"""Which application system a link uses, and which section (tier) that puts the role in (SPEC §5)."""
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
