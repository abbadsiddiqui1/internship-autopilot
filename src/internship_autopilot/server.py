"""The local web app: JSON API (SPEC §7) plus the built frontend, on 127.0.0.1 only."""
import json
import sqlite3
import subprocess
import threading
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import applications, auth, autoprep, companies, ext, notify, prep, resumes, roles, sessions, simplify_tracker, today
from . import profile as profile_mod
from .config import PROJECT_ROOT, Config, load_config
from .db import connect, now_iso
from .simplify import SyncError

FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"


class SyncState:
    """One background sync at a time; the app polls /api/status for progress."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.running = False
        self.step = ""
        self.last_error: str | None = None

    def start(self, cfg: Config) -> bool:
        with self.lock:
            if self.running:
                return False
            self.running, self.step, self.last_error = True, "Starting", None
        threading.Thread(target=self._run, args=(cfg,), daemon=True).start()
        return True

    def _run(self, cfg: Config) -> None:
        from .sync import run_sync

        conn = connect(cfg.path("database"))
        try:
            result = run_sync(cfg, conn, progress=self._progress)
            from . import autoprep, notify

            self.step = "Preparing new roles"
            prepped = autoprep.after_sync(cfg, conn, result.run_id)
            notify.after_sync(cfg, conn, result, prepped)
        except SyncError as e:
            self.last_error = str(e)
            from . import notify

            notify.sync_failed(cfg, str(e))
        except Exception as e:  # noqa: BLE001 - shown in the banner, also recorded in runs
            self.last_error = f"{type(e).__name__}: {e}"
        finally:
            conn.close()
            with self.lock:
                self.running, self.step = False, ""

    def _progress(self, step: str) -> None:
        self.step = step


class CompanyPatch(BaseModel):
    watch: bool | None = None
    notes: str | None = None
    manual: str | None = None  # "works" | "broken": my own check of a blocked site
    new_link: str | None = None


class RoleState(BaseModel):
    priority: int | None = None
    notes: str | None = None
    skipped: bool | None = None
    resume_variant: str | None = None  # a key of profile.RESUME_VARIANTS, or null to let the chooser pick


def create_app(cfg: Config | None = None) -> FastAPI:
    cfg = cfg or load_config()
    app = FastAPI(title="Internship Autopilot", docs_url="/api/docs", openapi_url="/api/openapi.json")
    # Only answer to localhost names (blocks DNS-rebinding pages from reaching the API).
    auth.install(app, cfg)  # token + origin check on every /api/* request (SPEC §15.2)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])
    app.state.cfg = cfg
    app.state.sync = SyncState()
    app.state.prep_jobs = ext.PrepJobs(cfg)
    new_days = int(cfg.raw.get("roles", {}).get("new_badge_days", 3))

    def db() -> Iterator[sqlite3.Connection]:
        conn = connect(cfg.path("database"))
        try:
            yield conn
        finally:
            conn.close()

    @app.exception_handler(applications.ApplicationError)
    async def _app_error(_: Request, e: applications.ApplicationError) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, status_code=400)

    # --- roles -----------------------------------------------------------------------------------

    @app.get("/api/roles")
    def list_roles(
        conn: sqlite3.Connection = Depends(db),
        tier: str | None = None,
        category: list[str] = Query(default=[]),
        q: str = "",
        location: str = "",
        remote: bool = False,
        degree: str = "any",
        posted_within: int | None = None,
        sponsorship: str | None = None,
        hide_applied: bool = False,
        hide_skipped: bool = False,
        only_new: bool = False,
        view: str = "all",
    ) -> dict[str, Any]:
        rows = roles.all_roles(conn)
        now = datetime.now(UTC)
        for r in rows:
            r["is_new"] = roles.is_new(r, now, new_days)
        if view != "all":  # view=all returns everything; the app filters locally for instant counts
            f = roles.Filters(tier=tier, categories=category, q=q, location=location, remote=remote, degree=degree,
                              posted_within=posted_within, sponsorship=sponsorship, hide_applied=hide_applied,
                              hide_skipped=hide_skipped, only_new=only_new, view=view)
            rows = roles.filter_roles(rows, f, now, new_days)
        return {"roles": rows, "new_badge_days": new_days,
                "stale_warning_weeks": cfg.raw.get("roles", {}).get("stale_warning_weeks", 6)}

    @app.patch("/api/roles/{role_id}/state")
    def patch_role_state(role_id: str, body: RoleState, conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        if roles.get_role(conn, role_id) is None:
            raise HTTPException(404, f"No role {role_id}")
        changes = body.model_dump(exclude_unset=True)
        if changes.get("resume_variant") not in (None, *profile_mod.RESUME_VARIANTS):
            raise HTTPException(400, f"Unknown resume type {changes['resume_variant']}")
        try:
            roles.set_state(conn, role_id, **changes)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        return roles.get_role(conn, role_id)

    @app.get("/api/roles/{role_id}/resume")
    def role_resume(role_id: str, conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        """Which resume this role gets and why, plus the types I can switch it to."""
        if (role := roles.get_role(conn, role_id)) is None:
            raise HTTPException(404, f"No role {role_id}")
        prof = profile_mod.load_profile(cfg)
        choice = profile_mod.resume_choice(prof, role)
        files = profile_mod.get(prof, "documents.resumes") or {}
        return {**choice, "label": profile_mod.resume_label(choice["variant"]), "override": role.get("resume_variant"),
                "options": [{"variant": v, "label": n, "uploaded": bool(files.get(v))}
                            for v, n in profile_mod.RESUME_VARIANTS.items()]}

    @app.post("/api/roles/{role_id}/open")
    def open_role(role_id: str, conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        role = roles.get_role(conn, role_id)
        if role is None:
            raise HTTPException(404, f"No role {role_id}")
        note = open_url(cfg, roles.apply_url(conn, role_id) or role["url"])
        roles.set_state(conn, role_id, opened_at=now_iso())
        return {**roles.get_role(conn, role_id), "open_note": note}

    # --- applications ------------------------------------------------------------------------------

    @app.get("/api/applications")
    def list_applications(conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        return {"applications": applications.list_all(conn), "stats": applications.stats(conn),
                "stages": applications.STAGES, "side_lane": applications.SIDE_LANE}

    @app.post("/api/applications", status_code=201)
    def create_application(body: dict[str, Any], conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        prof = profile_mod.load_profile(cfg)

        def pick(r: dict[str, Any]) -> str | None:
            variant, path = profile_mod.resume_for(prof, r)
            return profile_mod.resume_label(variant) if path else None

        return applications.create(conn, body, resume_picker=pick)

    @app.get("/api/applications/{app_id}")
    def get_application(app_id: int, conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        if (a := applications.get(conn, app_id)) is None:
            raise HTTPException(404, f"No application {app_id}")
        return {**a, "answers": ext.submitted_answers(conn, app_id)}  # what the extension saw me submit

    @app.patch("/api/applications/{app_id}")
    def patch_application(app_id: int, body: dict[str, Any], conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        note = body.pop("_note", None)
        return applications.update(conn, app_id, body, note=note)

    @app.delete("/api/applications/{app_id}", status_code=204)
    def delete_application(app_id: int, conn: sqlite3.Connection = Depends(db)) -> None:
        applications.delete(conn, app_id)

    # --- companies -----------------------------------------------------------------------------------

    @app.get("/api/companies")
    def list_companies(conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        succ = companies.load_successors(cfg.path("successors"))
        last = conn.execute("SELECT finished_at FROM runs WHERE kind = 'verify' AND ok = 1 ORDER BY id DESC LIMIT 1").fetchone()
        return {"companies": companies.list_for_tab(conn, cfg.easy_systems, succ), "groups": companies.GROUPS,
                "last_verified_at": last["finished_at"] if last else None}

    @app.patch("/api/companies/{name}")
    def patch_company(name: str, body: CompanyPatch, conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        change = body.model_dump(exclude_unset=True)
        manual, new_link = change.pop("manual", None), change.pop("new_link", None)
        if manual:
            try:
                ok = companies.record_manual_check(conn, name, manual, new_link, now_iso())
            except ValueError as e:
                raise HTTPException(400, str(e)) from e
            if not ok:
                raise HTTPException(404, f"No company {name}")
        if not companies.update_company(conn, name, **change):
            raise HTTPException(404, f"No company {name}")
        return {"ok": True}

    # --- profile, answers and prep (SPEC §6.5, §10) ----------------------------------------------------

    def profile_payload() -> dict[str, Any]:
        prof, ans = profile_mod.load_profile(cfg), profile_mod.load_answers(cfg)
        return {"profile": prof, "answers": ans, "missing": profile_mod.missing(prof, ans),
                "checklist": [{"path": p, "label": l} for p, l in profile_mod.CHECKLIST],
                "answer_checklist": [{"path": p, "label": l} for p, l in profile_mod.ANSWER_CHECKLIST],
                "llm_available": _llm_available()}

    def _llm_available() -> bool:
        from . import llm

        return llm.available(cfg)

    @app.get("/api/profile")
    def get_profile() -> dict[str, Any]:
        return profile_payload()

    @app.put("/api/profile")
    def put_profile(body: dict[str, Any]) -> dict[str, Any]:
        profile_mod.save_profile(cfg, body.get("profile", body))
        # Generated resumes in use are rebuilt so what gets uploaded matches the profile just saved.
        try:
            rebuilt, error = resumes.rebuild_in_use(cfg), None
        except resumes.ResumeError as e:
            rebuilt, error = [], str(e)
        return {**profile_payload(), "resumes_rebuilt": rebuilt, "resume_error": error}

    # --- resume variants (Phase 7) ---

    def _resumes(conn: sqlite3.Connection) -> dict[str, Any]:
        # How many of the roles I'm looking at (my saved filters) call for each resume type.
        f, now = notify.saved_filters(conn), datetime.now(UTC)
        counts: dict[str, int] = {}
        for r in roles.all_roles(conn):
            if roles.matches(r, f, now):
                v = profile_mod.resume_candidates(r)[0][0]
                counts[v] = counts.get(v, 0) + 1
        return {"variants": resumes.overview(cfg, profile_mod.load_profile(cfg), counts),
                "sections": resumes.SECTIONS}

    def _resume_call(fn: Any, *a: Any) -> Any:
        try:
            return fn(*a)
        except resumes.ResumeError as e:
            raise HTTPException(400, str(e)) from e

    @app.get("/api/resumes")
    def list_resumes(conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        return _resumes(conn)

    @app.put("/api/resumes/{variant}")
    def resume_layout(variant: str, body: dict[str, Any], conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        _resume_call(resumes.set_layout, cfg, variant, body)
        return _resumes(conn)

    @app.post("/api/resumes/{variant}/build")
    def resume_build(variant: str, conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        return {"built": _resume_call(resumes.build, cfg, variant), **_resumes(conn)}

    @app.post("/api/resumes/{variant}/use")
    def resume_use(variant: str, conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        return {"built": _resume_call(resumes.use, cfg, variant), **_resumes(conn)}

    @app.get("/api/resumes/{variant}/pdf")
    def resume_pdf(variant: str) -> FileResponse:
        if variant not in resumes.variants() or not (path := resumes.out_path(cfg, variant)).is_file():
            raise HTTPException(404, "Not built yet")
        return FileResponse(path, media_type="application/pdf", headers={"Cache-Control": "no-store"})

    @app.get("/api/answers")
    def get_answers() -> dict[str, Any]:
        return {"answers": profile_mod.load_answers(cfg)}

    @app.put("/api/answers")
    def put_answers(body: dict[str, Any]) -> dict[str, Any]:
        profile_mod.save_answers(cfg, body.get("answers", body))
        return profile_payload()

    @app.post("/api/profile/upload/{kind}")
    async def upload(kind: str, request: Request) -> dict[str, Any]:
        try:
            path = profile_mod.save_upload(cfg, kind, await request.body())
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        return {"path": path, **profile_payload()}

    @app.get("/api/prep/{role_id}")
    def get_prep(role_id: str, conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        if (p := prep.load_prep(conn, role_id)) is None:
            raise HTTPException(404, "No prep yet")
        return p

    @app.post("/api/prep/{role_id}")
    def make_prep(role_id: str, body: dict[str, Any] | None = None,
                  conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        import asyncio

        from . import llm

        role = roles.get_role(conn, role_id)
        if role is None:
            raise HTTPException(404, f"No role {role_id}")
        model = llm.ClaudePrep(cfg) if llm.available(cfg) else None
        return asyncio.run(prep.prepare(cfg, conn, role, model, note=(body or {}).get("note", "")))

    # --- Autopilot Fill extension (SPEC §15.3) ------------------------------------------------------------

    @app.get("/api/ext/pairing-code")
    def pairing_code() -> dict[str, Any]:
        return {"code": app.state.pairing.new_code(), "minutes": auth.PAIR_CODE_MINUTES,
                "extension_id": cfg.raw.get("extension", {}).get("id")}

    @app.post("/api/ext/pair")
    def pair(body: dict[str, Any]) -> dict[str, Any]:
        if not app.state.pairing.redeem(str(body.get("code") or "")):
            raise HTTPException(403, "That code is wrong or expired: get a new one in the app's Profile tab")
        return {"token": app.state.token}

    @app.get("/api/ext/status")
    def ext_status() -> dict[str, Any]:
        return {"ok": True, "app": "Internship Autopilot"}

    @app.get("/api/ext/match")
    def ext_match(url: str, conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        m = ext.match_role(conn, url)
        # A page that doesn't name its job (company site, redirect): in a session, the role it opened.
        s = sessions.current(conn)
        if s and s["current"] and m["how"] in (None, "recent"):
            m = {**m, "role": ext.brief(roles.get_role(conn, s["current"]["id"])), "how": "session"}
        return m

    @app.post("/api/ext/plan")
    def ext_plan(body: dict[str, Any], conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        role = roles.get_role(conn, body["role_id"]) if body.get("role_id") else None
        if body.get("role_id") and role is None:
            raise HTTPException(404, f"No role {body['role_id']}")
        return ext.plan(cfg, conn, role, body.get("fields") or [], app.state.prep_jobs)

    @app.get("/api/ext/file/{kind}")
    def ext_file(kind: str, role_id: str | None = None, conn: sqlite3.Connection = Depends(db)) -> FileResponse:
        role = roles.get_role(conn, role_id) if role_id else None
        path = ext.document_for(cfg, kind, role)
        if path is None:
            raise HTTPException(404, f"No {kind} in your profile")
        prof = profile_mod.load_profile(cfg)
        who = " ".join(x for x in (profile_mod.get(prof, "contact.first_name"), profile_mod.get(prof, "contact.last_name")) if x)
        filename = f"{who} {'Resume' if kind == 'resume' else kind.replace('_', ' ').title()}.pdf".strip()
        return FileResponse(path, media_type="application/pdf", filename=filename)

    @app.post("/api/ext/workday-account")
    def ext_workday_account(body: dict[str, Any], conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        try:
            return ext.record_workday_account(conn, str(body.get("url") or ""), body.get("company"))
        except ValueError as e:
            raise HTTPException(400, str(e)) from e

    @app.get("/api/workday-accounts")
    def get_workday_accounts(conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        return {"accounts": ext.workday_accounts(conn)}

    @app.post("/api/ext/capture")
    def ext_capture(body: dict[str, Any]) -> dict[str, Any]:
        try:
            path = ext.save_capture(cfg, str(body.get("url") or ""), str(body.get("html") or ""))
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        return {"saved": str(path.relative_to(cfg.root))}

    @app.post("/api/ext/simplify")
    def ext_simplify(body: dict[str, Any], conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        return simplify_tracker.import_tracker(cfg, conn, str(body.get("url") or ""), str(body.get("text") or "")[:2_000_000],
                                               str(body.get("json") or "")[:8_000_000], str(body.get("source_url") or ""))

    @app.post("/api/ext/submitted")
    def ext_submitted(body: dict[str, Any], conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        try:
            app_ = ext.record_submitted(cfg, conn, str(body.get("role_id") or ""), body.get("values") or [],
                                        str(body.get("url") or ""))
        except ValueError as e:
            raise HTTPException(404, str(e)) from e
        return {**app_, "session": sessions.for_role(conn, app_["role_id"])}  # side panel offers Next role

    # --- today and settings ----------------------------------------------------------------------------

    @app.get("/api/today")
    def get_today(conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        r = cfg.raw.get("roles", {})
        d = today.digest(conn, new_days=new_days, stale_warning_weeks=int(r.get("stale_warning_weeks", 6)))
        ready = autoprep.ready(conn)
        failed = [dict(x) for x in conn.execute("SELECT role_id, error FROM prep_queue WHERE status = 'error'")]
        return {**d, "ready": ready[:50], "autoprep": autoprep.status(cfg, conn), "prep_errors": failed,
                "session": sessions.current(conn)}

    # --- apply sessions (SPEC §15.6) -------------------------------------------------------------------

    @app.exception_handler(sessions.SessionError)
    async def _session_error(_: Request, e: sessions.SessionError) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, status_code=400)

    def open_current(conn: sqlite3.Connection, s: dict[str, Any] | None) -> dict[str, Any] | None:
        if s and s["current"]:
            note = open_url(cfg, roles.apply_url(conn, s["current"]["id"]) or s["current"]["url"])
            roles.set_state(conn, s["current"]["id"], opened_at=now_iso())
            return {**s, "open_note": note}
        return s

    @app.get("/api/sessions/current")
    def current_session(conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        return {"session": sessions.current(conn)}

    @app.post("/api/sessions", status_code=201)
    def start_session(body: dict[str, Any], conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        ids = body.get("role_ids") or [x["id"] for x in autoprep.ready(conn)]
        return {"session": open_current(conn, sessions.create(conn, list(ids)))}

    @app.post("/api/sessions/{sid}/next")
    def next_in_session(sid: int, body: dict[str, Any] | None = None, conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        body = body or {}
        s = sessions.get(conn, sid)
        if body.get("applied") and s and s["current"]:
            # "I submitted it": the confirmation page wasn't recognized, so log it from here.
            ext.record_submitted(cfg, conn, s["current"]["id"], [], "the apply session (you marked it submitted)")
        return {"session": open_current(conn, sessions.advance(conn, sid, skip=bool(body.get("skip"))))}

    @app.post("/api/sessions/{sid}/stop")
    def stop_session(sid: int, conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        return {"session": sessions.stop(conn, sid)}

    @app.post("/api/today/seen")
    def today_seen(conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        today.mark_seen(conn)
        return {"ok": True}

    SETTINGS_ALLOWED = {notify.FILTERS_KEY}

    @app.get("/api/settings/{key}")
    def get_setting(key: str, conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        if key not in SETTINGS_ALLOWED:
            raise HTTPException(404, f"Unknown setting {key}")
        return {"key": key, "value": notify.get_setting(conn, key)}

    @app.put("/api/settings/{key}")
    def put_setting(key: str, body: dict[str, Any], conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        if key not in SETTINGS_ALLOWED:
            raise HTTPException(404, f"Unknown setting {key}")
        notify.set_setting(conn, key, body.get("value"))
        return {"ok": True}

    # --- sync and status ---------------------------------------------------------------------------

    @app.post("/api/sync", status_code=202)
    def start_sync() -> dict[str, Any]:
        started = app.state.sync.start(cfg)
        return {"started": started, "running": True}

    @app.get("/api/status")
    def status(conn: sqlite3.Connection = Depends(db)) -> dict[str, Any]:
        return status_payload(conn, app.state.sync)

    # --- frontend ----------------------------------------------------------------------------------

    if (FRONTEND_DIST / "assets").exists():
        app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        if path.startswith("api/"):
            raise HTTPException(404)
        candidate = (FRONTEND_DIST / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(FRONTEND_DIST.resolve()):
            return FileResponse(candidate)
        index = FRONTEND_DIST / "index.html"
        if not index.exists():
            raise HTTPException(503, "Frontend not built: run `npm run build` in frontend/")
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    return app


def open_command(cfg: Config, url: str) -> list[str]:
    if urlparse(url).scheme not in ("http", "https"):
        raise HTTPException(400, f"Refusing to open non-web link {url!r}")
    return [part.replace("{url}", url) for part in cfg.raw["open_command"]]


def _run_open(cmd: list[str]) -> str | None:
    """Run an open command; return its error text, or None if it worked."""
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired) as e:
        return str(e)
    return None if done.returncode == 0 else (done.stderr.strip() or f"exit code {done.returncode}")


def open_url(cfg: Config, url: str) -> str | None:
    """Open the link with the configured command. If that fails (say the configured browser isn't
    installed), fall back to the default browser and return a note saying so; fail loudly if both fail."""
    cmd = open_command(cfg, url)
    error = _run_open(cmd)
    if error is None:
        return None
    fallback = ["open", url]
    if cmd == fallback or (fallback_error := _run_open(fallback)) is not None:
        raise HTTPException(502, f"Couldn't open {url}: {error}")
    return f"Opened in your default browser because {' '.join(cmd[:-1])} failed: {error}"


def status_payload(conn: sqlite3.Connection, sync: SyncState | None = None) -> dict[str, Any]:
    last = conn.execute("SELECT * FROM runs WHERE kind = 'sync' AND finished_at IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
    last_ok = conn.execute("SELECT * FROM runs WHERE kind = 'sync' AND ok = 1 ORDER BY id DESC LIMIT 1").fetchone()
    counts = dict(conn.execute("SELECT tier, COUNT(*) FROM roles WHERE is_open = 1 GROUP BY tier").fetchall())
    error = None
    if last is not None and not last["ok"]:
        error = json.loads(last["notes"] or "{}").get("error", "Sync failed")
    if sync is not None and sync.last_error:
        error = sync.last_error
    warnings = json.loads(last_ok["notes"] or "{}").get("warnings", []) if last_ok else []
    return {
        "last_sync_at": last_ok["finished_at"] if last_ok else None,
        "last_attempt_at": last["finished_at"] if last else None,
        "upstream_sha": last_ok["upstream_sha"] if last_ok else None,
        "upstream_time": last_ok["upstream_time"] if last_ok else None,
        "readme_count": last_ok["readme_count"] if last_ok else None,
        "computed_count": last_ok["computed_count"] if last_ok else None,
        "counts": {"easy": counts.get("Easy apply", 0), "other": counts.get("Everything else", 0)},
        "error": error,
        "warnings": warnings,
        "sync_running": bool(sync and sync.running),
        "sync_step": sync.step if sync else "",
    }


def serve(cfg: Config) -> None:
    import uvicorn

    server = cfg.raw["server"]
    if server["host"] not in ("127.0.0.1", "localhost"):
        raise SystemExit("server.host must be 127.0.0.1 (localhost only)")
    uvicorn.run(create_app(cfg), host=server["host"], port=int(server["port"]), log_level="info")
