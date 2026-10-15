"""Save one live Greenhouse job (with its application questions) and one Lever apply page as test
fixtures for the prep question parsers (SPEC §10). Re-run by hand if a format changes."""
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from internship_autopilot.config import load_config  # noqa: E402
from internship_autopilot.http import PoliteClient  # noqa: E402

OUT = ROOT / "tests/fixtures/prep"
GH = "https://boards-api.greenhouse.io/v1/boards/muonspace/jobs/5266679007?questions=true"
GH_BOARD = "https://boards-api.greenhouse.io/v1/boards/muonspace"
LEVER_APPLY = "https://jobs.lever.co/rhombus-systems/59e7a5f3-b457-491d-af08-b629ad35e380/apply"
LEVER_API = "https://api.lever.co/v0/postings/rhombus-systems/59e7a5f3-b457-491d-af08-b629ad35e380"


async def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    async with PoliteClient(load_config()) as http:
        for name, url in (("greenhouse_job.json", GH), ("greenhouse_board.json", GH_BOARD), ("lever_posting.json", LEVER_API)):
            status, data = await http.get_json(url)
            print(status, url)
            (OUT / name).write_text(json.dumps({"_source": url, "data": data}, indent=1, ensure_ascii=False))
        r = await http.fetch_page(LEVER_APPLY, max_bytes=3_000_000)
        print(r.status, LEVER_APPLY)
        (OUT / "lever_apply.html").write_text(f"<!-- source: {LEVER_APPLY} -->\n" + r.body)


asyncio.run(main())
