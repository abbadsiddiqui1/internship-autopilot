"""Split open Summer 2027 roles into Easy apply vs Everything else, by application system."""
import csv
import json
import sys
from collections import Counter
from urllib.parse import urlparse

summer_path, easy_co_path, out_dir = sys.argv[1:4]
roles = [r for r in json.load(open(summer_path)) if r["active"]]
easy_ids = {i for c in json.load(open(easy_co_path)) for i in c["summer2027_ids"]}

EASY_SYSTEMS = {"Greenhouse", "Lever", "Ashby", "Workable", "Rippling", "BambooHR", "JazzHR", "Recruitee",
                "Teamtailor", "Breezy", "Jobvite", "SmartRecruiters", "Pinpoint"}
ACCOUNT_SYSTEMS = {"Workday", "iCIMS", "Oracle Cloud", "Taleo", "SuccessFactors", "Eightfold", "Avature",
                   "Paylocity", "Dayforce", "UKG", "ADP", "Phenom", "BrassRing"}


def system(r):
    u = r["url"].lower()
    host = urlparse(u).netloc
    if r["ats"] != "Company site":
        return r["ats"]
    if "gh_jid=" in u or host.endswith("grnh.se") or "greenhouse" in host:
        return "Greenhouse"
    if "pinpointhq.com" in host:
        return "Pinpoint"
    if "jibeapply.com" in host:
        return "Jibe"
    return "Company site"


rows = []
for r in roles:
    sysname = system(r)
    tier = "Easy apply" if sysname in EASY_SYSTEMS else "Everything else"
    why = ("One page, no account, resume upload fills most fields" if tier == "Easy apply"
           else ("Usually needs an account and a multi-step form" if sysname in ACCOUNT_SYSTEMS
                 else "Company's own careers site; effort varies"))
    rows.append({**r, "system": sysname, "tier": tier, "tier_reason": why, "on_easy_list": r["id"] in easy_ids})

cols = ["tier", "company", "title", "category", "locations", "terms", "degrees", "sponsorship", "date_posted",
        "system", "tier_reason", "on_easy_list", "url", "simplify_url", "id"]
for tier, fname in (("Easy apply", "roles_easy_apply.csv"), ("Everything else", "roles_everything_else.csv")):
    sel = sorted([r for r in rows if r["tier"] == tier], key=lambda r: (r["date_posted"], r["company"].lower()), reverse=True)
    with open(f"{out_dir}/{fname}", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in sel:
            r2 = dict(r)
            r2["sponsorship"] = "Not specified" if r2["sponsorship"] == "Other" else r2["sponsorship"]
            r2["on_easy_list"] = "Yes" if r2["on_easy_list"] else ""
            w.writerow(r2)
    print(fname, len(sel))

json.dump(rows, open(f"{out_dir}/roles_summer2027.json", "w"), indent=1)
c = Counter((r["tier"], r["category"]) for r in rows)
for k in sorted(c):
    print(k, c[k])
print(Counter(r["system"] for r in rows if r["tier"] == "Easy apply"))
print(Counter(r["system"] for r in rows if r["tier"] != "Easy apply").most_common(12))
