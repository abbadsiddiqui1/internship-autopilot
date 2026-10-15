"""Reproduce SimplifyJobs/Summer2027-Internships README.md filtering from listings.json.

Rules copied from list_updater (commands.cmd_readme_update, listings.filter_summer,
listings.mark_stale_listings, category.ensure_categories) at the cloned commit:
  - is_visible
  - any term contains "Summer 2027"
  - date_posted > 1777618800 (2026-05-01 00:00 PT)
  - company_url not in BLOCKED_COMPANIES
  - stale: date_posted older than 2 months (days/30 >= 2) -> inactive
  - README.md shows active only
"""
import json
import sys
from datetime import datetime, timezone
from urllib.parse import urlparse

src, out = sys.argv[1], sys.argv[2]
listings = json.load(open(src))

EARLIEST = 1777618800
BLOCKED = {"https://simplify.jobs/c/jerry"}
CAT = {
    "Software": "Software Engineering",
    "Product": "Product Management",
    "AI/ML/Data": "Data Science, AI & Machine Learning",
    "Quant": "Quantitative Finance",
    "Hardware": "Hardware Engineering",
}
now = datetime.now()


def ats_of(url: str) -> str:
    host = urlparse(url).netloc.lower()
    path = urlparse(url).path.lower()
    table = [
        ("greenhouse.io", "Greenhouse"),
        ("lever.co", "Lever"),
        ("ashbyhq.com", "Ashby"),
        ("myworkdayjobs.com", "Workday"),
        ("myworkdaysite.com", "Workday"),
        ("workday.com", "Workday"),
        ("icims.com", "iCIMS"),
        ("smartrecruiters.com", "SmartRecruiters"),
        ("taleo.net", "Taleo"),
        ("oraclecloud.com", "Oracle Cloud"),
        ("successfactors", "SuccessFactors"),
        ("jobvite.com", "Jobvite"),
        ("bamboohr.com", "BambooHR"),
        ("workable.com", "Workable"),
        ("eightfold.ai", "Eightfold"),
        ("avature.net", "Avature"),
        ("rippling.com", "Rippling"),
        ("dayforcehcm.com", "Dayforce"),
        ("ultipro.com", "UKG"),
        ("ukg.net", "UKG"),
        ("paylocity.com", "Paylocity"),
        ("adp.com", "ADP"),
        ("jazzhr.com", "JazzHR"),
        ("applytojob.com", "JazzHR"),
        ("recruitee.com", "Recruitee"),
        ("teamtailor.com", "Teamtailor"),
        ("breezy.hr", "Breezy"),
        ("phenompeople.com", "Phenom"),
        ("brassring.com", "BrassRing"),
        ("simplify.jobs", "Simplify"),
    ]
    for key, name in table:
        if key in host or (key == "successfactors" and key in url.lower()):
            return name
    return "Company site"


EASY = {"Greenhouse", "Lever", "Ashby", "Workable", "Recruitee", "Teamtailor", "Breezy", "JazzHR", "BambooHR", "Rippling", "Jobvite"}

rows = []
for l in listings:
    if not l.get("is_visible"):
        continue
    if not any("Summer 2027" in t for t in l.get("terms", [])):
        continue
    if l["date_posted"] <= EARLIEST:
        continue
    if any(b in l.get("company_url", "").lower() for b in BLOCKED):
        continue
    active = bool(l.get("active"))
    age_months = (now - datetime.fromtimestamp(l["date_posted"])).days / 30
    if age_months >= 2:
        active = False
    cat = CAT.get(l.get("category"), l.get("category"))
    ats = ats_of(l["url"])
    rows.append({
        "id": l["id"],
        "company": l["company_name"].strip(),
        "title": l["title"].strip(),
        "category": cat,
        "locations": "; ".join(l.get("locations", [])),
        "terms": ", ".join(l.get("terms", [])),
        "degrees": ", ".join(l.get("degrees", [])),
        "sponsorship": l.get("sponsorship", ""),
        "date_posted": datetime.fromtimestamp(l["date_posted"], tz=timezone.utc).date().isoformat(),
        "date_updated": datetime.fromtimestamp(l["date_updated"], tz=timezone.utc).date().isoformat(),
        "ats": ats,
        "easy_apply": ats in EASY,
        "url": l["url"],
        "simplify_url": f"https://simplify.jobs/p/{l['id']}" if l["source"] == "Simplify" else "",
        "company_url": l.get("company_url", ""),
        "source": l["source"],
        "active": active,
    })

rows.sort(key=lambda r: (r["date_posted"], r["company"].lower()), reverse=True)
json.dump(rows, open(out, "w"), indent=1)
act = [r for r in rows if r["active"]]
print("summer 2027 total", len(rows), "active", len(act))
from collections import Counter
print(Counter(r["category"] for r in act))
print(Counter(r["ats"] for r in act).most_common(20))
print("easy", sum(r["easy_apply"] for r in act))
print("oldest active", min(r["date_posted"] for r in act), "newest", max(r["date_posted"] for r in act))
print(Counter(r["sponsorship"] for r in act))
