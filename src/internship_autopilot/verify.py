"""`intern verify-easy` (SPEC §9.2): re-check every easy-application company's careers link with real
HTTP, find replacements for dead ones without asking me, detect the application system and count
open internships on its public API. Only BLOCKED results are left for me to check by hand."""
import asyncio
import csv
import json
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from html import unescape
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from . import ats, companies, llm, simplify
from .classify import COMPANY_SITE, system_of
from .config import Config
from .db import now_iso, transaction
from .http import FetchResult, PoliteClient

OK, MOVED, ON_ATS = "OK", "MOVED", "CAREERS_ON_ATS"
NOT_FOUND, BLOCKED, PARKED, DEAD, TIMEOUT, ERROR = "NOT_FOUND", "BLOCKED", "PARKED", "DEAD", "TIMEOUT", "ERROR"
WORKING = {OK, MOVED, ON_ATS}
NEEDS_REPLACEMENT = {NOT_FOUND, DEAD, PARKED}
CACHE_HOURS = 24

WORKS = "Works"
MOVED_STATUS = "Moved - new link"
ACQUIRED = "Acquired or renamed - new link"
ACQUIRED_NO_LINK = "Acquired - no careers link found"
NO_CAREERS = "Site up, no careers page"
GONE = "Company gone"

BOT_TITLES = ("just a moment", "attention required", "access denied", "pardon our interruption", "security check",
              "are you a robot", "verify you are human", "request rejected", "403 forbidden", "bot verification")
BOT_BODY = ("cf-chl-", "cf_chl_", "/cdn-cgi/challenge-platform", "px-captcha", "captcha-delivery.com",
            "_incapsula_resource", "request unsuccessful. incapsula")
PARKED_MARKERS = ("domain is for sale", "this domain may be for sale", "buy this domain", "domain for sale",
                  "hugedomains", "sedoparking", "parkingcrew", "bodis.com", "afternic", "dan.com/buy",
                  "this domain has expired", "parked free", "domain name is for sale", "is for sale!",
                  "the domain name", "godaddy.com/domainsearch")
SOFT_404 = re.compile(r"(?i)\b(404|page not found|not found|page (can|could)n.t be found|does ?n.t exist|no longer available)\b")
TWO_PART_TLDS = {"co.uk", "com.au", "co.jp", "com.br", "co.in", "co.nz", "com.sg", "co.il", "com.mx", "co.za", "com.cn"}


@dataclass
class Check:
    url: str
    verdict: str
    status: int | None = None
    final_url: str = ""
    chain: list[tuple[str, int]] = field(default_factory=list)
    title: str = ""
    error: str | None = None
    boards: list[ats.Board] = field(default_factory=list)
    cached: bool = False

    def describe(self) -> str:
        hops = " → ".join(f"{u} ({s})" for u, s in self.chain[-4:]) or self.url
        return f"{self.verdict}: {self.error or hops}"


def site(url: str) -> str:
    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    parts = host.split(".")
    n = 3 if ".".join(parts[-2:]) in TWO_PART_TLDS else 2
    return ".".join(parts[-n:])


def same_page(a: str, b: str) -> bool:
    """Same URL ignoring scheme, www, trailing slash, query and #fragment (the seed's "Works")."""
    def key(u: str) -> tuple[str, str]:
        p = urlparse(u)
        return (p.hostname or "").lower().removeprefix("www."), p.path.rstrip("/").lower()
    return key(a) == key(b)


def page_title(body: str) -> str:
    m = re.search(r"(?is)<title[^>]*>(.*?)</title>", body)
    return re.sub(r"\s+", " ", unescape(m.group(1))).strip()[:200] if m else ""


def judge(start: str, r: FetchResult) -> Check:
    c = Check(url=start, verdict=ERROR, status=r.status, final_url=r.final_url, chain=r.chain, error=r.error)
    if r.error_kind in ("dns", "connect", "tls"):
        c.verdict = DEAD
        return c
    if r.error_kind == "timeout":
        c.verdict = TIMEOUT
        return c
    if r.error_kind:
        return c
    body_low = r.body.lower()
    c.title = page_title(r.body)
    title_low = c.title.lower()
    status = r.status or 0
    if status in (401, 403, 429, 999) or any(t in title_low for t in BOT_TITLES) or (
            len(r.body) < 30_000 and any(b in body_low for b in BOT_BODY)):
        c.verdict = BLOCKED
    elif status in (404, 410):
        c.verdict = NOT_FOUND
    elif 200 <= status < 300:
        if any(m in body_low[:60_000] for m in PARKED_MARKERS) and ("for sale" in body_low or "parked" in body_low
                                                                    or "expired" in body_low):
            c.verdict = PARKED
        elif SOFT_404.search(c.title):
            c.verdict = NOT_FOUND
        elif system_of(r.final_url) not in (COMPANY_SITE, "Simplify") and site(start) != site(r.final_url):
            c.verdict = ON_ATS
        else:
            c.verdict = OK if site(start) == site(r.final_url) else MOVED
        c.boards = ats.detect_boards(r.final_url + " " + r.body)
    else:
        c.error = c.error or f"HTTP {status}"
    return c


class Verifier:
    def __init__(self, cfg: Config, conn: sqlite3.Connection, http: PoliteClient, now: datetime | None = None,
                 use_llm: bool | None = None):
        self.cfg, self.conn, self.http = cfg, conn, http
        self.now = now or datetime.now(UTC)
        self.succ = companies.load_successors(cfg.path("successors"))
        listings = simplify.load_listings(cfg.path("simplify_repo"))
        self.by_norm = companies.index_by_norm(listings)
        self.use_llm = llm.available(cfg) if use_llm is None else use_llm
        self.cache_hits = 0
        self.llm_calls = 0

    # --- one URL ------------------------------------------------------------------------------

    async def check(self, url: str) -> Check:
        row = self.conn.execute("SELECT * FROM link_checks WHERE url = ?", (url,)).fetchone()
        if row and datetime.fromisoformat(row["checked_at"]) > self.now - timedelta(hours=CACHE_HOURS):
            self.cache_hits += 1
            boards = [ats.Board(*b) for b in json.loads(row["board_token"] or "[]")]
            return Check(url=url, verdict=row["verdict"], status=row["status_code"], final_url=row["final_url"] or url,
                         chain=[tuple(h) for h in json.loads(row["redirect_chain"] or "[]")], title=row["page_title"] or "",
                         error=row["error"], boards=boards, cached=True)
        tries = [url]
        if url.startswith("http://"):
            tries = ["https://" + url[len("http://"):], url]  # try https first
        c = Check(url=url, verdict=ERROR)
        for t in tries:
            c = judge(t, await self.http.fetch_page(t))
            if c.verdict not in (DEAD, TIMEOUT, ERROR):
                break
        c.url = url
        self._save(url, c)
        if c.verdict in WORKING and c.final_url and c.final_url != url:
            # The redirect target becomes the working link; remember it was just loaded too.
            landed = Check(url=c.final_url, verdict=ON_ATS if c.verdict == ON_ATS else OK, status=c.status,
                           final_url=c.final_url, chain=[(c.final_url, c.status or 200)], title=c.title, boards=c.boards)
            self._save(c.final_url, landed)
        return c

    def _save(self, url: str, c: Check) -> None:
        self.conn.execute(
            """INSERT OR REPLACE INTO link_checks (url, checked_at, verdict, status_code, final_url, redirect_chain,
                 page_title, error, system_detected, board_token) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (url, now_iso(self.now), c.verdict, c.status, c.final_url, json.dumps(c.chain), c.title, c.error,
             system_of(c.final_url) if c.final_url else None, json.dumps([[b.system, b.token] for b in c.boards])))

    # --- replacement chain (SPEC §9.2 step 3) -----------------------------------------------------

    def simplify_candidates(self, name: str) -> list[str]:
        out: list[str] = []
        hits = sorted(companies.direct_hits(name, self.by_norm, self.succ), key=lambda l: -l["date_posted"])
        for l in hits[:10]:
            boards = ats.detect_boards(l["url"])
            if boards and boards[0].url:
                out.append(boards[0].url)
            elif system_of(l["url"]) == COMPANY_SITE:
                p = urlparse(l["url"])
                out.append(f"{p.scheme}://{p.netloc}/")
        return list(dict.fromkeys(out))[:3]

    async def ats_candidates(self, name: str, old_urls: list[str]) -> list[str]:
        out: list[str] = []
        for u in old_urls:
            for b in ats.detect_boards(u):
                if b.system in ats.API_SYSTEMS and await ats.board_jobs(self.http, self.conn, b, self.now) is not None:
                    out.append(b.url)
        # Guess a Greenhouse token from the name; accept only if the board's own name matches.
        slug = re.sub(r"[^a-z0-9]", "", name.lower())
        for token in dict.fromkeys([slug, companies.norm(name)]):
            if len(token) >= 3:
                board_name = await ats.greenhouse_board_name(self.http, self.conn, token, self.now)
                if board_name and companies.norm(board_name) == companies.norm(name):
                    out.append(ats.Board("Greenhouse", token).url)
        return list(dict.fromkeys(out))

    def acceptable_llm_link(self, url: str, name: str, old_urls: list[str]) -> bool:
        allowed = {site(u) for u in old_urls if u}
        if name in self.succ.careers:
            allowed.add(site(self.succ.careers[name]))
        return site(url) in allowed or system_of(url) not in (COMPANY_SITE, "Simplify")

    # --- one company ---------------------------------------------------------------------------

    async def verify(self, co: sqlite3.Row) -> dict[str, Any]:
        """Works = the 2018 link itself still loads; otherwise the current working link, then the chain."""
        name = co["name"]
        old, cur = co["link_2018"] or "", co["working_link"] or ""
        old_urls = list(dict.fromkeys(u for u in (cur, old) if u))
        acquired = name in self.succ.successors or co["link_status"] in (ACQUIRED, ACQUIRED_NO_LINK)
        primary = await self.check(old) if old else None
        out: dict[str, Any] = {"name": name, "verdict": primary.verdict if primary else ERROR, "problem": None}

        if primary and primary.verdict in WORKING:
            stays = primary.verdict == OK and same_page(old, primary.final_url)
            link = old if stays else primary.final_url
            status = WORKS if stays else (ACQUIRED if acquired else MOVED_STATUS)
            out.update(link_status=status, working_link=link, checked_by="Live HTTP check", link_note=primary.describe())
            return await self.add_ats(out, primary)

        secondary = await self.check(cur) if cur and cur != old else None
        if secondary and secondary.verdict in WORKING:
            link = cur if secondary.verdict == OK else secondary.final_url
            if acquired:
                status = ACQUIRED
            elif primary and primary.verdict in (BLOCKED, TIMEOUT, ERROR) and co["link_status"] == WORKS:
                status = WORKS  # couldn't re-check the 2018 link; nothing says it changed
            else:
                status = MOVED_STATUS
            out.update(verdict=secondary.verdict, link_status=status, working_link=link, checked_by="Live HTTP check",
                       link_note=f"2018 link {primary.describe() if primary else 'missing'}; current link {secondary.describe()}")
            return await self.add_ats(out, secondary)

        checks = [x for x in (primary, secondary) if x]
        c = primary or secondary
        assert c is not None
        start = c.url

        if any(x.verdict == BLOCKED for x in checks):  # can't tell from here: the one case left to me
            b = next(x for x in checks if x.verdict == BLOCKED)
            if co["checked_by"] == companies.MANUAL:  # I already checked this one by hand; keep my result
                out.update(verdict=co["verdict"], link_status=co["link_status"], working_link=co["working_link"],
                           checked_by=companies.MANUAL,
                           link_note=f"{co['link_note']} (Automated check still blocked, HTTP {b.status}.)")
                return out
            out.update(verdict=BLOCKED, link_status=co["link_status"], working_link=co["working_link"],
                       checked_by="Live HTTP check (blocked)",
                       link_note=f"{b.describe()}. The site blocks automated checks; open it by hand.",
                       problem=f"Blocked automated check (HTTP {b.status}); open {b.url} by hand")
            return out

        if all(x.verdict in (TIMEOUT, ERROR) for x in checks):
            out.update(link_status=co["link_status"], working_link=co["working_link"],
                       checked_by="Live HTTP check (no answer)",
                       link_note=f"{c.describe()}. Kept the previous result; will retry on the next run.")
            return out

        if c.verdict not in NEEDS_REPLACEMENT:
            c = next(x for x in checks if x.verdict in NEEDS_REPLACEMENT)
        out["verdict"] = c.verdict

        # NOT_FOUND / DEAD / PARKED: find a replacement automatically.
        tried: list[str] = []

        async def simplify_board() -> list[str]:
            return self.simplify_candidates(name)

        async def ats_board() -> list[str]:
            return await self.ats_candidates(name, old_urls)

        async def successor() -> list[str]:
            return [self.succ.careers[name]] if name in self.succ.careers else []

        # In order; each source is only consulted if the ones before it found nothing that works.
        for source, find in (("Simplify job board", simplify_board), ("ATS board API", ats_board),
                             ("Successor careers page", successor)):
            for u in await find():
                cc = await self.check(u)
                tried.append(f"{source}: {u} → {cc.verdict}")
                if cc.verdict in WORKING:
                    link = u if cc.verdict == OK else cc.final_url
                    status = ACQUIRED if source == "Successor careers page" or acquired else MOVED_STATUS
                    out.update(link_status=status, working_link=link, checked_by=f"Live HTTP check ({source})",
                               link_note=f"Old link {c.describe()}. Replaced with {source.lower()}.")
                    return await self.add_ats(out, cc)
        if self.use_llm:
            self.llm_calls += 1
            note, _ = self.succ.successors.get(name, ("", []))
            context = f"Known history: {note}." if note else ""
            try:
                url, why = await asyncio.to_thread(llm.find_careers_page, self.cfg, name, c.url, context)
            except Exception as e:  # noqa: BLE001 - the chain just ends without it
                url, why = None, f"web search failed: {type(e).__name__}"
            if url and self.acceptable_llm_link(url, name, old_urls):
                cc = await self.check(url)
                tried.append(f"Claude web search: {url} → {cc.verdict}")
                if cc.verdict in WORKING:
                    link = url if cc.verdict == OK else cc.final_url
                    status = ACQUIRED if acquired else MOVED_STATUS
                    out.update(link_status=status, working_link=link, checked_by="Claude web search, then live HTTP check",
                               link_note=f"Old link {c.describe()}. {why}")
                    return await self.add_ats(out, cc)
            else:
                tried.append(f"Claude web search: {url or 'nothing'} ({why or 'not on an accepted domain'})")
        else:
            tried.append("Claude web search: skipped (no ANTHROPIC_API_KEY in .env)")

        # Nothing works.
        reason = f"Old link {c.describe()}. Tried: " + ("; ".join(tried) if tried else "no candidates")
        if acquired:
            status = ACQUIRED_NO_LINK
        elif c.verdict == NOT_FOUND:
            p = urlparse(c.final_url or start)
            home = await self.check(f"{p.scheme}://{p.netloc}/")
            status = NO_CAREERS if home.verdict in WORKING or home.verdict == BLOCKED else GONE
        else:
            status = GONE
        out.update(link_status=status, working_link="", checked_by="Live HTTP check (replacement chain)",
                   link_note=reason, problem=f"{status}: {reason}")
        return out

    async def add_ats(self, out: dict[str, Any], c: Check) -> dict[str, Any]:
        """SPEC §9.2 step 5: the application system on the final page and its open internships."""
        boards = [b for b in c.boards if b.system in ats.API_SYSTEMS] or c.boards
        system = boards[0].system if boards else system_of(c.final_url or c.url)
        out.update(ats_system=system, ats_token=boards[0].token if boards else None,
                   ats_interns_open=None, ats_intern_titles=None)
        if boards and boards[0].system in ats.API_SYSTEMS:
            jobs = await ats.board_jobs(self.http, self.conn, boards[0], self.now)
            if jobs is not None:
                interns = ats.internships(jobs)
                out.update(ats_interns_open=len(interns), ats_intern_titles=json.dumps([j["title"] for j in interns[:5]]))
        return out


async def run_verify(cfg: Config, conn: sqlite3.Connection, *, now: datetime | None = None,
                     use_llm: bool | None = None, limit: int | None = None,
                     progress: Any = None) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    run_id = conn.execute("INSERT INTO runs (kind, started_at, ok) VALUES ('verify', ?, 0)", (now_iso(),)).lastrowid
    rows = conn.execute("SELECT * FROM companies ORDER BY name").fetchall()[:limit]
    async with PoliteClient(cfg) as http:
        v = Verifier(cfg, conn, http, now, use_llm)
        gate = asyncio.Semaphore(12)
        done = 0

        async def one(co: sqlite3.Row) -> dict[str, Any]:
            nonlocal done
            async with gate:
                r = await v.verify(co)
            done += 1
            if progress:
                progress(done, len(rows), co["name"], r["link_status"])
            return r

        results = await asyncio.gather(*(one(co) for co in rows))
        requests = http.requests_made

    ts = now_iso(now)
    with transaction(conn):
        for r in results:
            conn.execute(
                """UPDATE companies SET link_status = :link_status, working_link = :working_link, link_note = :link_note,
                     checked_by = :checked_by, checked_at = :ts, verdict = :verdict,
                     ats_system = COALESCE(:ats_system, ats_system), ats_token = COALESCE(:ats_token, ats_token),
                     ats_interns_open = :ats_interns_open, ats_intern_titles = :ats_intern_titles,
                     problem = :problem,
                     problem_reported_at = CASE WHEN :problem IS NULL OR :problem IS NOT problem THEN NULL
                                                ELSE problem_reported_at END
                   WHERE name = :name""",
                {"ats_system": None, "ats_token": None, "ats_interns_open": None, "ats_intern_titles": None,
                 **r, "ts": ts})
        summary = {
            "companies": len(results),
            "verdicts": dict(_count(r["verdict"] for r in results)),
            "link_status": dict(_count(r["link_status"] for r in results)),
            "http_requests": requests,
            "cache_hits": v.cache_hits,
            "llm_calls": v.llm_calls,
            "blocked": sorted(r["name"] for r in results if r["verdict"] == BLOCKED),
        }
        conn.execute("UPDATE runs SET finished_at = ?, ok = 1, computed_count = ?, notes = ? WHERE id = ?",
                     (now_iso(), len(results), json.dumps(summary), run_id))
    summary["report"] = str(write_report(cfg, conn, now))
    return summary


def _count(items: Any) -> list[tuple[str, int]]:
    from collections import Counter

    return Counter(items).most_common()


def write_report(cfg: Config, conn: sqlite3.Connection, now: datetime) -> Path:
    """Every company where the live check disagrees with the Oct 15 seed file."""
    seed_file = cfg.path("seed_dir") / "easy_application_companies.json"
    seed = {c["company"]: c for c in json.loads(seed_file.read_text())} if seed_file.exists() else {}
    out_dir = cfg.path("logs_dir") / "reports"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"verify-vs-seed-{now:%Y-%m-%d}.csv"
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["company", "seed_status", "live_status", "seed_link", "live_link", "verdict", "checked_by", "note"])
        for co in conn.execute("SELECT * FROM companies ORDER BY name"):
            s = seed.get(co["name"])
            if not s:
                continue
            seed_link, live_link = s["working_link"] or "", co["working_link"] or ""
            if s["link_status"] != co["link_status"] or site(seed_link) != site(live_link):
                w.writerow([co["name"], s["link_status"], co["link_status"], seed_link, live_link, co["verdict"],
                            co["checked_by"], co["link_note"]])
    return path
