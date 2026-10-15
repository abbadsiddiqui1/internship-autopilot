"""Merge Simplify cross-reference (easy.json) with link verification results into the seed file."""
import csv
import json
import sys
from collections import Counter

easy_path, verify_path, roles_path, out_dir = sys.argv[1:5]
easy = json.load(open(easy_path))
roles = {r["id"]: r for r in json.load(open(roles_path))}
ver = {}
with open(verify_path) as f:
    for row in csv.DictReader(f, delimiter="\t"):
        ver[int(row["idx"])] = row

LINK_STATUS = {
    "OK": "Works",
    "MOVED": "Moved - new link",
    "ACQUIRED": "Acquired or renamed - new link",
    "RENAMED": "Acquired or renamed - new link",
    "ACQ_NOLINK": "Acquired - no careers link found",
    "NO_CAREERS": "Site up, no careers page",
    "GONE": "Company gone",
    "PENDING": "Not checked yet",
}

out = []
for i, c in enumerate(easy):
    v = ver.get(i, {"verdict": "PENDING", "current_link": "", "note": "", "method": ""})
    s27 = [roles[x] for x in c["summer2027_ids"] if x in roles]
    n_easy = sum(1 for r in s27 if r["tier"] == "Easy apply")
    out.append({
        "company": c["company"],
        "link_2018": c["url"],
        "link_status": LINK_STATUS[v["verdict"]],
        "working_link": v["current_link"],
        "link_note": v["note"],
        "checked_by": {"fetch": "Loaded the page", "search": "Web search (site-restricted)",
                       "known successor": "Known acquisition", "known": "Known company history", "": ""}.get(v["method"], v["method"]),
        "hiring_status": c["status"],
        "summer2027_open": c["n_summer2027_active"],
        "summer2027_easy_apply": n_easy,
        "open_any_term": c["n_active_any"],
        "best_current_posting": c["best_title"],
        "best_current_posting_url": c["best_url"],
        "application_system_now": c["ats_now"],
        "acquired_or_renamed": c["successor_note"],
        "successor_summer2027_open": c["successor_s27_active"] if c["successor_names"] else "",
        "location_2018": c["location"],
        "summer2027_ids": " ".join(c["summer2027_ids"]),
    })

cols = list(out[0].keys())
with open(f"{out_dir}/easy_application_companies.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=cols)
    w.writeheader()
    w.writerows(out)
json.dump(out, open(f"{out_dir}/easy_application_companies.json", "w"), indent=1)
print(Counter(o["link_status"] for o in out))
print(Counter(o["hiring_status"] for o in out))
print("with working link:", sum(1 for o in out if o["working_link"]))
