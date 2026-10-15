"""Claude API access (SPEC §9.2 step 3, §10). The key comes from .env as ANTHROPIC_API_KEY."""
import json
import os
import re
from pathlib import Path
from typing import Any

from .config import Config

FALLBACK_BETA = "server-side-fallback-2026-07-01"


def load_env(root: Path) -> None:
    """Read KEY=VALUE lines from the project's .env without overriding the real environment."""
    env = root / ".env"
    if not env.exists():
        return
    for line in env.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def available(cfg: Config) -> bool:
    load_env(cfg.root)
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def client(cfg: Config) -> Any:
    import anthropic

    load_env(cfg.root)
    return anthropic.Anthropic()


def text_of(response: Any) -> str:
    return "".join(b.text for b in response.content if getattr(b, "type", "") == "text")


def first_json(text: str) -> Any:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except ValueError:
        return None


def find_careers_page(cfg: Config, company: str, old_url: str, context: str) -> tuple[str | None, str]:
    """Ask Claude, with web search, for the company's official careers page. Returns (url, why)."""
    c = client(cfg)
    prompt = (
        f"Find the official careers (jobs) page for the company \"{company}\". In 2018 its careers page was "
        f"{old_url}, which no longer works. {context}\n"
        "Search the web. Only give a URL on the company's own website, its acquirer's website, or its job board "
        "on an applicant tracking system (Greenhouse, Lever, Ashby, Workday, ...). If the company no longer "
        "exists and has no successor, say so.\n"
        'Finish with one line of JSON: {"url": "<careers page URL or null>", "reason": "<one sentence>"}'
    )
    messages: list[dict[str, Any]] = [{"role": "user", "content": prompt}]
    response = None
    for _ in range(3):  # a long server-tool turn can pause; resume it
        response = c.beta.messages.create(
            model=cfg.raw["models"]["draft"],
            max_tokens=4000,
            betas=[FALLBACK_BETA],
            fallbacks="default",
            output_config={"effort": "low"},
            tools=[{"type": "web_search_20260209", "name": "web_search", "max_uses": 4}],
            messages=messages,
        )
        if response.stop_reason != "pause_turn":
            break
        messages = [*messages, {"role": "assistant", "content": response.content}]
    if response is None or response.stop_reason == "refusal":
        return None, "Claude declined the search"
    data = first_json(text_of(response)) or {}
    url = data.get("url")
    return (url if isinstance(url, str) and url.startswith("http") else None), str(data.get("reason", ""))
