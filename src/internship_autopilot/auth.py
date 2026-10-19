"""Who may call the local API (SPEC §15.2). Any website I visit can send requests to 127.0.0.1, so every
/api/* request must carry the app's token: the web UI gets it in a same-site HttpOnly cookie when it
loads, the extension gets it once by pairing. Requests from any other origin are refused."""
import json
import secrets
import threading
import time
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .config import Config

COOKIE = "autopilot_token"
HEADER = "x-autopilot-token"
PAIR_PATH = "/api/ext/pair"
PAIR_CODE_MINUTES = 10
PAIR_MAX_TRIES = 5


def token_path(cfg: Config) -> Path:
    return cfg.path("database").parent / "auth.json"  # data/auth.json: gitignored, never logged


def load_token(cfg: Config) -> str:
    path = token_path(cfg)
    if path.exists():
        token = json.loads(path.read_text()).get("token")
        if token:
            return token
    token = secrets.token_urlsafe(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"token": token}))
    path.chmod(0o600)
    return token


def extension_origin(cfg: Config) -> str:
    return f"chrome-extension://{cfg.raw.get('extension', {}).get('id', '')}"


def allowed_origins(cfg: Config) -> set[str]:
    port = cfg.raw["server"]["port"]
    return {f"http://127.0.0.1:{port}", f"http://localhost:{port}", extension_origin(cfg)}


class Pairing:
    """Short-lived codes shown in the app (Profile tab) and typed into the extension's setup page."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.code: str | None = None
        self.expires = 0.0
        self.tries = 0

    def new_code(self) -> str:
        with self.lock:
            self.code = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(8))
            self.expires = time.monotonic() + PAIR_CODE_MINUTES * 60
            self.tries = 0
            return self.code

    def redeem(self, code: str) -> bool:
        with self.lock:
            if not self.code or time.monotonic() > self.expires:
                return False
            self.tries += 1
            ok = secrets.compare_digest(code.strip().upper().replace("-", ""), self.code)
            if ok or self.tries >= PAIR_MAX_TRIES:
                self.code = None  # one use; too many wrong guesses burns the code
            return ok


def install(app: FastAPI, cfg: Config) -> None:
    token = load_token(cfg)
    origins = allowed_origins(cfg)
    ext_origin = extension_origin(cfg)
    app.state.token = token
    app.state.pairing = Pairing()

    @app.middleware("http")
    async def guard(request: Request, call_next):  # type: ignore[no-untyped-def]
        path = request.url.path
        if not path.startswith("/api/"):
            response = await call_next(request)
            if path == "/" or not path.startswith("/assets"):
                # The app's own page: hand it the token. Strict = never sent on requests from other sites.
                response.set_cookie(COOKIE, token, httponly=True, samesite="strict", max_age=10 * 365 * 86400)
            return response
        origin = request.headers.get("origin")
        if origin is not None and origin not in origins:
            return JSONResponse({"detail": f"Requests from {origin} are not allowed"}, status_code=403)
        if path == PAIR_PATH:
            if origin != ext_origin:
                return JSONResponse({"detail": "Pairing is only for the Autopilot Fill extension"}, status_code=403)
            return await call_next(request)
        sent = request.headers.get(HEADER) or request.cookies.get(COOKIE) or ""
        if not secrets.compare_digest(sent, token):
            return JSONResponse({"detail": "Not authorized: reload the app, or pair the extension again"},
                                status_code=401)
        return await call_next(request)
