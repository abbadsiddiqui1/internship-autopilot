"""Parse j-delaney/easy-application README (last updated 2018-04-16) and cross-reference each
company against SimplifyJobs listings.json (all terms, active + inactive, ~17k listings).

Verification signals per company:
  1. Direct match: company appears in Simplify's maintained internship data (name match,
     manually reviewed; known false positives excluded).
  2. Successor match: company was acquired / renamed since 2018 (curated, high-confidence
     list below) and the successor's internship activity is reported instead.
  3. Neither: no internship postings found in Simplify data; career-page link not yet
     HTTP-checked (workspace cannot reach company sites) -> done by the build's link checker.
"""
import json
import re
import sys
from datetime import datetime, timezone
from urllib.parse import urlparse

readme, listings_path, summer_path, out = sys.argv[1:5]
text = open(readme, encoding="utf-8").read()
data = text.split("<!-- BEGIN DATA -->", 1)[1]

companies = []
for line in data.splitlines():
    m = re.match(r"^\|\s*\[(.+?)\]\((.+?)\)\s*\|\s*(.*?)\s*\|\s*$", line)
    if m:
        companies.append({"company": m.group(1).strip(), "url": m.group(2).strip(), "location": m.group(3).strip()})

listings = [l for l in json.load(open(listings_path)) if l.get("is_visible", True)]
summer = {r["id"]: r for r in json.load(open(summer_path))}

# Name matches reviewed by hand that are a different company with the same name.
FALSE_MATCH = {
    "Seamless": "Seamless.AI",          # food delivery (Grubhub) vs sales-data startup
    "The League": "League",             # dating app vs Toronto health-benefits company
    "Pivotal": "Pivotal Software",      # Pivotal Software (pivotal.io) vs eVTOL company on jobs.lever.co/pivotal
}

# High-confidence acquisitions / renames since 2018. (note, [Simplify company names to look up])
SUCCESSOR = {
    "A9": ("Folded into Amazon (Amazon Search)", ["Amazon"]),
    "AltSchool": ("Became Altitude Learning (2019)", []),
    "AppNexus": ("Acquired by AT&T as Xandr (2018); Xandr acquired by Microsoft (2022)", ["Microsoft"]),
    "Apptio": ("Acquired by IBM (2023)", ["IBM"]),
    "Bitnami": ("Acquired by VMware (2019); VMware acquired by Broadcom (2023)", []),
    "Clustrix": ("Acquired by MariaDB (2018)", []),
    "Codecademy": ("Acquired by Skillsoft (2022)", []),
    "Codefights": ("Renamed CodeSignal", []),
    "CoreOS": ("Acquired by Red Hat (2018)", ["Red Hat", "IBM"]),
    "Counsyl": ("Acquired by Myriad Genetics (2018)", ["Myriad Genetics"]),
    "CreditKarma": ("Acquired by Intuit (2020)", ["Intuit"]),
    "Edmodo": ("Shut down (2022)", []),
    "Elasticsearch": ("Renamed Elastic", []),
    "Element.ai": ("Acquired by ServiceNow (2020)", ["ServiceNow"]),
    "Elemental Technologies": ("Acquired by Amazon Web Services (2015)", ["Amazon"]),
    "Evernote": ("Acquired by Bending Spoons (2023)", []),
    "Facebook": ("Renamed Meta (2021)", ["Meta"]),
    "Fitbit": ("Acquired by Google (2021)", ["Google"]),
    "Hipmunk": ("Shut down (2020)", []),
    "HomeAway": ("Now Vrbo, part of Expedia Group", ["Expedia Group"]),
    "Hulu": ("Owned by Disney", ["The Walt Disney Company"]),
    "Infinera": ("Acquired by Nokia (2025)", ["Nokia"]),
    "Interactive Intelligence": ("Acquired by Genesys (2016)", []),
    "Jawbone": ("Liquidated (2017)", []),
    "Jet": ("Acquired by Walmart (2016); Jet.com shut down (2020)", ["Walmart"]),
    "LinkedIn": ("Owned by Microsoft", ["Microsoft"]),
    "Linode": ("Acquired by Akamai (2022)", ["Akamai Technologies"]),
    "Looker": ("Acquired by Google (2020)", ["Google"]),
    "Machine Zone": ("Acquired by AppLovin (2020)", []),
    "Marketo": ("Acquired by Adobe (2018)", ["Adobe"]),
    "MLab": ("Acquired by MongoDB (2018)", ["MongoDB"]),
    "MuleSoft": ("Acquired by Salesforce (2018)", ["Salesforce"]),
    "Munchery": ("Shut down (2019)", []),
    "Narrative Science": ("Acquired by Salesforce / Tableau (2021)", ["Salesforce"]),
    "Nervana Systems": ("Acquired by Intel (2016)", ["Intel"]),
    "Nest": ("Part of Google", ["Google"]),
    "Niantic": ("Games sold to Scopely (2025); Niantic Spatial spun out", ["Niantic Spatial"]),
    "Pandora": ("Acquired by SiriusXM (2019)", []),
    "Pivotal": ("Acquired by VMware (2019); VMware acquired by Broadcom (2023)", []),
    "Postmates": ("Acquired by Uber (2020)", ["Uber"]),
    "Quip": ("Acquired by Salesforce (2016)", ["Salesforce"]),
    "Redis-Labs": ("Renamed Redis", []),
    "Seamless": ("Part of Grubhub", []),
    "Segment": ("Acquired by Twilio (2020)", ["Twilio"]),
    "SendGrid": ("Acquired by Twilio (2019)", ["Twilio"]),
    "Shazam": ("Acquired by Apple (2018)", ["Apple"]),
    "Sift Science": ("Renamed Sift", []),
    "Slack": ("Acquired by Salesforce (2021)", ["Salesforce"]),
    "SmartThings": ("Owned by Samsung", ["Samsung"]),
    "Snapchat": ("Company is Snap Inc.", ["Snap"]),
    "Square": ("Parent company renamed Block (2021)", ["Block"]),
    "Tableau": ("Acquired by Salesforce (2019)", ["Salesforce"]),
    "The Climate Corporation": ("Owned by Bayer (Climate FieldView)", []),
    "Tumblr": ("Acquired by Automattic (2019)", []),
    "Twitch": ("Owned by Amazon", ["Amazon"]),
    "Twitter": ("Rebranded as X (2023)", []),
    "Venmo": ("Owned by PayPal", ["PayPal"]),
    "Weebly": ("Acquired by Square / Block (2018)", ["Block"]),
    "Zappos": ("Owned by Amazon", ["Amazon"]),
    "Zenefits": ("Acquired by TriNet (2022)", []),
    "Zynga": ("Acquired by Take-Two Interactive (2022)", []),
    "Bungie": ("Acquired by Sony (2022)", ["Sony Interactive Entertainment", "Sony"]),
}

SUFFIX = re.compile(r"\b(inc|llc|ltd|corp|corporation|co|company|technologies|technology|labs|lab|hq|software|systems|group|the|io|ai|app)\b")


def norm(name):
    n = name.lower().replace("&", "and")
    n = re.sub(r"\(.*?\)", " ", n)
    n = re.sub(r"[^a-z0-9 ]", " ", n)
    n = SUFFIX.sub(" ", n)
    return re.sub(r"\s+", "", n)


ATS = [("greenhouse.io", "Greenhouse"), ("lever.co", "Lever"), ("ashbyhq.com", "Ashby"), ("myworkday", "Workday"),
       ("icims.com", "iCIMS"), ("smartrecruiters.com", "SmartRecruiters"), ("taleo.net", "Taleo"), ("oraclecloud.com", "Oracle Cloud"),
       ("jobvite.com", "Jobvite"), ("workable.com", "Workable"), ("eightfold.ai", "Eightfold"), ("rippling.com", "Rippling"),
       ("bamboohr.com", "BambooHR"), ("avature.net", "Avature"), ("successfactors", "SuccessFactors")]
EASY = {"Greenhouse", "Lever", "Ashby", "Workable", "Jobvite", "Rippling", "BambooHR"}


def ats(url):
    u = url.lower()
    h = urlparse(u).netloc
    for k, v in ATS:
        if k in h or (k == "successfactors" and k in u):
            return v
    # company-hosted pages that embed Greenhouse
    if "gh_jid=" in u:
        return "Greenhouse"
    return "Company site"


by_name = {}
for l in listings:
    by_name.setdefault(l["company_name"], []).append(l)
by_norm = {}
for nm, ls in by_name.items():
    by_norm.setdefault(norm(nm), []).extend(ls)


def summarize(ls):
    s27 = [l for l in ls if l["id"] in summer]
    s27a = [l for l in s27 if summer[l["id"]]["active"]]
    act = [l for l in ls if l.get("active")]
    latest = max(ls, key=lambda l: l["date_posted"]) if ls else None
    if s27a:
        best = max(s27a, key=lambda l: l["date_posted"])
    elif act:
        best = max(act, key=lambda l: l["date_posted"])
    else:
        best = latest
    return s27, s27a, act, latest, best


def fmt_date(ts):
    return datetime.fromtimestamp(ts, tz=timezone.utc).date().isoformat()


results = []
for c in companies:
    name = c["company"]
    hits = [l for l in by_norm.get(norm(name), []) if l["company_name"] != FALSE_MATCH.get(name)]
    s27, s27a, act, latest, best = summarize(hits)

    succ_note, succ_names = SUCCESSOR.get(name, ("", []))
    succ_hits = [l for n in succ_names for l in by_name.get(n, [])]
    ss27, ss27a, sact, slatest, sbest = summarize(succ_hits)

    if s27a:
        status = "Hiring - Summer 2027 open"
    elif act:
        status = "Hiring - other term open"
    elif hits:
        status = "Interned recently - nothing open"
    elif succ_note and ss27a:
        status = "Acquired/renamed - successor hiring Summer 2027"
    elif succ_note and any(w in succ_note for w in ("Shut down", "Liquidated")) and not succ_names:
        status = "Defunct"
    elif succ_note:
        status = "Acquired/renamed"
    else:
        status = "No internship postings found"

    ats_used = sorted({ats(l["url"]) for l in hits})
    if not ats_used:
        still_easy = ""
    elif all(a in EASY for a in ats_used):
        still_easy = "Yes"
    elif any(a in EASY for a in ats_used):
        still_easy = "Partly"
    else:
        still_easy = "No"

    results.append({
        **c,
        "status": status,
        "successor_note": succ_note,
        "successor_names": ", ".join(succ_names),
        "successor_s27_active": len(ss27a),
        "successor_best_url": sbest["url"] if (succ_note and sbest and not hits) else "",
        "matched_name": hits[0]["company_name"] if hits else "",
        "n_listings_total": len(hits),
        "n_summer2027_active": len(s27a),
        "n_active_any": len(act),
        "last_posted": fmt_date(latest["date_posted"]) if latest else "",
        "ats_now": ", ".join(ats_used),
        "still_easy": still_easy,
        "best_title": best["title"] if best else "",
        "best_url": best["url"] if best else "",
        "best_is_active": bool(best and (best.get("active") or (best["id"] in summer and summer[best["id"]]["active"]))),
        "summer2027_ids": [l["id"] for l in s27a],
        "link_scheme": urlparse(c["url"]).scheme,
    })

json.dump(results, open(out, "w"), indent=1)
from collections import Counter
print("companies", len(companies))
for k, v in Counter(r["status"] for r in results).most_common():
    print(f"  {v:4}  {k}")
print("still easy (of matched):", Counter(r["still_easy"] for r in results if r["still_easy"]))
print("summer 2027 open roles at listed companies:", sum(r["n_summer2027_active"] for r in results))
print("http:// links:", sum(r["link_scheme"] == "http" for r in results))
print([ (r["company"], r["successor_s27_active"]) for r in results if r["status"].startswith("Acquired/renamed - successor")])
