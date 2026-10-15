"""Call each public job-board API once against a live company and save the (trimmed) response
as a test fixture in tests/fixtures/ats/ (SPEC §9.3). Re-run by hand if an API changes shape."""
import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from internship_autopilot.config import load_config  # noqa: E402
from internship_autopilot.http import PoliteClient  # noqa: E402

OUT = ROOT / "tests/fixtures/ats"
TARGETS = {
    "Greenhouse": ("GET", "https://boards-api.greenhouse.io/v1/boards/point72/jobs", None),
    "Lever": ("GET", "https://api.lever.co/v0/postings/rhombus-systems?mode=json&skip=0&limit=100", None),
    "Ashby": ("GET", "https://api.ashbyhq.com/posting-api/job-board/skydio", None),
    "Workday": ("POST", "https://expedia.wd108.myworkdayjobs.com/wday/cxs/expedia/search/jobs",
                {"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": "intern"}),
    "Workable": ("GET", "https://apply.workable.com/api/v1/widget/accounts/scout-clean-energy?details=true", None),
    "Recruitee": ("GET", "https://bunq.recruitee.com/api/offers/", None),
}
DROP = {"content", "description", "descriptionHtml", "descriptionPlain", "lists", "additional", "additionalPlain",
        "opening", "openingPlain", "descriptionBody", "descriptionBodyPlain", "requirements", "benefits", "metadata",
        "data_compliance", "departments", "offices", "translations", "open_questions"}


def trim(x):
    if isinstance(x, dict):
        return {k: trim(v) for k, v in x.items() if k not in DROP}
    if isinstance(x, list):
        return [trim(v) for v in x[:25]]
    return x


async def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    async with PoliteClient(load_config()) as http:
        for system, (method, url, body) in TARGETS.items():
            if method == "GET":
                status, data = await http.get_json(url)
            else:
                status, data = await http.post_json(url, body, headers={"Accept-Language": "en-US"})
            print(f"{system:10} {status} {url}")
            if status == 200 and data is not None:
                (OUT / f"{system.lower()}.json").write_text(json.dumps(
                    {"_source": url, "_fetched": datetime.now(UTC).isoformat(timespec="seconds"), "data": trim(data)},
                    indent=1, ensure_ascii=False))


asyncio.run(main())
