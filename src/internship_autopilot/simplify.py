"""The SimplifyJobs/Summer2027-Internships clone: fast-forward, load and validate listings.json, and
reproduce the repo's own README filter (SPEC §4.1). Everything that doesn't match fails loudly."""
import json
import re
import subprocess
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

LISTINGS_PATH = ".github/scripts/listings.json"
README_COMMIT_PREFIX = "Updating READMEs"
DEFAULT_TZ = "America/Los_Angeles"
FETCH_RETRY_SECONDS = 30
TERM = "Summer 2027"

# The 15 keys every listing has, with their JSON types (SPEC §4.1).
LISTING_KEYS: dict[str, tuple[type, ...]] = {
    "id": (str,),
    "company_name": (str,),
    "title": (str,),
    "url": (str,),
    "company_url": (str,),
    "locations": (list,),
    "terms": (list,),
    "category": (str, type(None)),
    "degrees": (list,),
    "sponsorship": (str,),
    "active": (bool,),
    "is_visible": (bool,),
    "date_posted": (int,),
    "date_updated": (int,),
    "source": (str,),
}
LONG_CATEGORIES = {
    "Software Engineering",
    "Product Management",
    "Data Science, AI & Machine Learning",
    "Quantitative Finance",
    "Hardware Engineering",
}

Listing = dict[str, Any]


class SyncError(Exception):
    """Stops the sync; shown as an error banner."""


@dataclass(frozen=True)
class Rules:
    blocked: frozenset[str]  # lowercased company_url substrings
    earliest: int
    stale_months_simplify: int
    stale_months_other: int
    category_map: dict[str, str]
    # Upstream's scripts compare naive local times (datetime.now() vs datetime.fromtimestamp()) on a machine
    # set to this zone, so across a daylight-saving change a listing's age is off by an hour. Ported as is.
    tz: ZoneInfo = ZoneInfo(DEFAULT_TZ)


@dataclass
class SelfCheck:
    readme_sha: str
    readme_time: datetime
    readme_count: int
    count_at_readme: int
    warnings: list[str] = field(default_factory=list)
    crossed_stale: list[str] = field(default_factory=list)  # open at README build, stale now


# --- git -----------------------------------------------------------------------------------

def git(repo: Path, *args: str) -> str:
    try:
        proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired as e:
        raise SyncError(f"git {' '.join(args)} timed out in {repo}") from e
    if proc.returncode != 0:
        raise SyncError(f"git {' '.join(args)} failed in {repo}: {proc.stderr.strip() or proc.stdout.strip()}")
    return proc.stdout


def fast_forward(repo: Path, branch: str) -> None:
    """git fetch upstream <branch> && git merge --ff-only upstream/<branch>. Never forces."""
    if not (repo / ".git").exists():
        raise SyncError(f"{repo} is not a git clone (SPEC §3)")
    current = git(repo, "symbolic-ref", "--short", "HEAD").strip()
    if current != branch:
        raise SyncError(f"{repo} is on branch {current!r}, expected {branch!r}")
    try:
        git(repo, "fetch", "--quiet", "upstream", branch)
    except SyncError:
        time.sleep(FETCH_RETRY_SECONDS)  # one retry with backoff (SPEC §2.4): networks drop connections
        git(repo, "fetch", "--quiet", "upstream", branch)
    try:
        git(repo, "merge", "--ff-only", "--quiet", f"upstream/{branch}")
    except SyncError as e:
        raise SyncError(f"Fast-forward to upstream/{branch} failed; not forcing. {e}") from e


def head(repo: Path) -> tuple[str, datetime]:
    sha, ts = git(repo, "log", "-1", "--format=%H %ct").split()
    return sha, datetime.fromtimestamp(int(ts), UTC)


# --- listings ------------------------------------------------------------------------------

def parse_listings(text: str, where: str) -> list[Listing]:
    try:
        listings = json.loads(text)
    except json.JSONDecodeError as e:
        raise SyncError(f"{where}: not valid JSON ({e})") from e
    validate(listings, where)
    return listings


def load_listings(repo: Path) -> list[Listing]:
    path = repo / LISTINGS_PATH
    if not path.exists():
        raise SyncError(f"{path} not found")
    return parse_listings(path.read_text(encoding="utf-8"), str(path))


def listings_at(repo: Path, sha: str) -> list[Listing]:
    return parse_listings(git(repo, "show", f"{sha}:{LISTINGS_PATH}"), f"{LISTINGS_PATH} at {sha[:9]}")


def validate(listings: Any, where: str) -> None:
    if not isinstance(listings, list):
        raise SyncError(f"{where}: expected a JSON list, got {type(listings).__name__}")
    problems: list[str] = []
    expected = set(LISTING_KEYS)
    seen: set[str] = set()
    for i, l in enumerate(listings):
        lid = l.get("id", f"#{i}") if isinstance(l, dict) else f"#{i}"
        if not isinstance(l, dict):
            problems.append(f"{lid}: not an object")
            continue
        if (keys := set(l)) != expected:
            missing, extra = sorted(expected - keys), sorted(keys - expected)
            problems.append(f"{lid}: keys changed (missing {missing}, new {extra})")
            continue
        for k, types in LISTING_KEYS.items():
            # bool is an int subclass; don't let True pass as a date
            if not isinstance(l[k], types) or (int in types and isinstance(l[k], bool)):
                problems.append(f"{lid}: {k} is {type(l[k]).__name__}")
        if lid in seen:
            problems.append(f"{lid}: duplicate id")
        seen.add(lid)
        if len(problems) >= 20:
            break
    if problems:
        raise SyncError(f"{where}: schema check failed:\n  " + "\n  ".join(problems))


# --- the README filter, with rules read from upstream's source --------------------------------

def _find(pattern: str, text: str, where: str, flags: int = 0) -> re.Match[str]:
    if m := re.search(pattern, text, flags):
        return m
    raise SyncError(f"Can't find /{pattern}/ in {where}; upstream code changed")


def read_rules(repo: Path, tz: str = DEFAULT_TZ) -> Rules:
    const_p, cmds_p, cat_p = (repo / "list_updater" / f for f in ("constants.py", "commands.py", "category.py"))
    for p in (const_p, cmds_p, cat_p):
        if not p.exists():
            raise SyncError(f"{p} not found; upstream code moved")
    const, cmds, cat = const_p.read_text(), cmds_p.read_text(), cat_p.read_text()
    blocked_src = _find(r"BLOCKED_COMPANIES[^=]*=\s*\{(.*?)\}", const, str(const_p), re.S).group(1)
    blocked = frozenset(u.lower() for u in re.findall(r"[\"']([^\"']+)[\"']", blocked_src))
    non = int(_find(r"^NON_SIMPLIFY_INACTIVE_THRESHOLD_MONTHS\s*=\s*(\d+)", const, str(const_p), re.M).group(1))
    simp = int(_find(r"^SIMPLIFY_INACTIVE_THRESHOLD_MONTHS\s*=\s*(\d+)", const, str(const_p), re.M).group(1))
    earliest = int(_find(r'filter_summer\(\s*\w+,\s*"2027",\s*earliest_date=(\d+)\s*\)', cmds, str(cmds_p)).group(1))
    map_src = _find(r"category_mapping\s*=\s*\{(.*?)\}", cat, str(cat_p), re.S).group(1)
    category_map = dict(re.findall(r'"([^"]+)":\s*"([^"]+)"', map_src))
    if not category_map:
        raise SyncError(f"category_mapping in {cat_p} is empty; upstream code changed")
    return Rules(blocked, earliest, simp, non, category_map, ZoneInfo(tz))


def is_summer(l: Listing, rules: Rules) -> bool:
    """upstream listings.filter_summer"""
    return (
        l["is_visible"]
        and any(TERM in t for t in l["terms"])
        and l["date_posted"] > rules.earliest
        and not any(b in l["company_url"].lower() for b in rules.blocked)
    )


def is_stale(l: Listing, rules: Rules, at: datetime) -> bool:
    """upstream listings.mark_stale_listings, in its machine's local wall-clock time (see Rules.tz)"""
    local = lambda t: t.astimezone(rules.tz).replace(tzinfo=None)  # noqa: E731
    age_months = (local(at) - local(datetime.fromtimestamp(l["date_posted"], UTC))).days / 30
    limit = rules.stale_months_simplify if l["source"] == "Simplify" else rules.stale_months_other
    return age_months >= limit


def is_open(l: Listing, rules: Rules, at: datetime) -> bool:
    return is_summer(l, rules) and l["active"] and not is_stale(l, rules, at)


def open_listings(listings: list[Listing], rules: Rules, at: datetime) -> list[Listing]:
    return [l for l in listings if is_open(l, rules, at)]


def category_of(l: Listing, rules: Rules) -> str:
    return rules.category_map.get(l["category"], l["category"])


def check_categories(listings: list[Listing], rules: Rules) -> None:
    """Upstream re-classifies "Other"/missing categories with a keyword model we don't port; stop if any appear."""
    bad = [f"{l['id']} ({l['category']!r})" for l in listings
           if is_summer(l, rules) and category_of(l, rules) not in LONG_CATEGORIES]
    if bad:
        raise SyncError(f"{len(bad)} Summer 2027 listings have an unknown category: " + ", ".join(bad[:10]))


def close_reason(l: Listing | None, rules: Rules, at: datetime) -> str:
    if l is None:
        return "removed from listings.json"
    if not l["is_visible"]:
        return "hidden"
    if not any(TERM in t for t in l["terms"]):
        return "no longer a Summer 2027 term"
    if not l["active"]:
        return "marked inactive"
    if is_stale(l, rules, at):
        return "stale (posted 2+ months ago)"
    return "filtered out (date or blocked company)"


# --- README self-check -------------------------------------------------------------------------

README_COUNT_RE = r"### Browse (\d+) Internship Roles by Category"
# The README workflow builds a little before it commits; allow roles crossing the stale line then.
BUILD_WINDOW = timedelta(minutes=10)


README_TIME_RE = re.compile(rf"^{README_COMMIT_PREFIX} at (\w+ \d{{1,2}}, \d{{4}} \d{{2}}:\d{{2}}:\d{{2}})")


def check_clock(subject: str, committed: datetime, rules: Rules) -> None:
    """The README commit says when it was built in upstream's local time; it must match the commit time in
    the zone we assume, or our stale cutoff would drift by hours."""
    m = README_TIME_RE.match(subject)
    if not m:
        return  # upstream's fallback message ("Auto commit: update README") carries no time
    stamped = datetime.strptime(m.group(1), "%B %d, %Y %H:%M:%S")
    expected = committed.astimezone(rules.tz).replace(tzinfo=None)
    if abs(stamped - expected) > BUILD_WINDOW:
        off = round((stamped - committed.replace(tzinfo=None)).total_seconds() / 3600, 1)
        raise SyncError(f"Upstream's clock changed: its README commit says {m.group(1)} (UTC{off:+g}), not "
                        f"{rules.tz.key} time. Set simplify_timezone in config.yaml to upstream's zone.")


def self_check(repo: Path, rules: Rules, head_sha: str, head_listings: list[Listing], now: datetime) -> SelfCheck:
    """The computed open count must equal the README's 'Browse N' for the commit that built it."""
    out = git(repo, "log", "-1", "--format=%H %ct", f"--grep=^{README_COMMIT_PREFIX}").split()
    if not out:
        raise SyncError(f"No '{README_COMMIT_PREFIX}' commit found in {repo}")
    rsha, rtime = out[0], datetime.fromtimestamp(int(out[1]), UTC)
    check_clock(git(repo, "log", "-1", "--format=%s", rsha), rtime, rules)
    readme_count = int(_find(README_COUNT_RE, git(repo, "show", f"{rsha}:README.md"), f"README.md at {rsha[:9]}").group(1))

    warnings: list[str] = []
    same = rsha == head_sha or not git(repo, "diff", "--name-only", rsha, head_sha, "--", LISTINGS_PATH).strip()
    if same:
        built_from = head_listings
    else:
        behind = len(git(repo, "rev-list", f"{rsha}..{head_sha}", "--", LISTINGS_PATH).split())
        warnings.append(
            f"README rebuild hasn't landed yet: {behind} listings update(s) after {rsha[:9]}; "
            f"README count checked against that commit")
        built_from = listings_at(repo, rsha)

    at_build = {l["id"] for l in open_listings(built_from, rules, rtime)}
    at_build_start = {l["id"] for l in open_listings(built_from, rules, rtime - BUILD_WINDOW)}
    if not (len(at_build) <= readme_count <= len(at_build_start)):
        raise SyncError(
            f"Count mismatch: README.md at {rsha[:9]} says {readme_count} open roles, "
            f"computed {len(at_build)} from the same listings.json. The upstream filter may have changed.")

    open_now = {l["id"] for l in open_listings(head_listings, rules, now)}
    head_at_build = {l["id"]: l for l in head_listings if is_open(l, rules, rtime)}
    crossed = sorted(i for i, l in head_at_build.items() if i not in open_now and is_stale(l, rules, now))
    return SelfCheck(rsha, rtime, readme_count, len(at_build), warnings, crossed)
