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


# --- prep (SPEC §10): Haiku classifies and extracts, Sonnet drafts ----------------------------------

from pydantic import BaseModel  # noqa: E402


class _Fact(BaseModel):
    fact: str
    source: str


class _Facts(BaseModel):
    facts: list[_Fact]


class _Choice(BaseModel):
    key: str


class _Draft(BaseModel):
    answer: str
    used_fact_ids: list[int]


class _Picks(BaseModel):
    bullet_ids: list[int]


class _Keywords(BaseModel):
    keywords: list[str]


DRAFT_SYSTEM = """You draft answers to internship application questions for one specific applicant, who will review and \
submit every answer themselves.

Hard rules:
- Use only facts from the applicant's profile, their saved answer (raw notes in their own voice), the job description \
and the numbered company facts. Never invent experiences, numbers, skills, dates or opinions.
- If the question needs a fact you don't have, write [NEEDS YOUR INPUT: what is missing] at that spot.
- Answer the exact wording of this form's question, first person, plain and specific. No generic praise.
- Name specific things about this company and team, taken only from the numbered company facts; list the ids of the \
facts you used in used_fact_ids.
- Pick the experiences and projects from the profile that best match this job.
- Stay under the character limit (and word limit if given)."""


class ClaudePrep:
    """The real Claude-backed implementation of prep.PrepLLM."""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.client = client(cfg)
        self.model = cfg.raw["models"]["draft"]
        self.small = cfg.raw["models"]["classify"]

    def _small(self, prompt: str, schema: type[BaseModel], max_tokens: int = 2000) -> Any:
        r = self.client.messages.parse(model=self.small, max_tokens=max_tokens, output_format=schema,
                                       output_config={"effort": "low"},
                                       messages=[{"role": "user", "content": prompt}])
        return r.parsed_output

    def extract_facts(self, company: str, texts: list[tuple[str, str]]) -> list[dict[str, str]]:
        sources = "\n\n".join(f"<source url=\"{u}\">\n{t[:8000]}\n</source>" for u, t in texts)
        out = self._small(
            f"List 4-10 short, specific facts about {company} and the team/role (product, mission, what the team "
            "works on, technologies, customers) that are stated in these sources. Copy facts only from the text; "
            "no outside knowledge, no praise. Give the source url for each.\n\n" + sources, _Facts)
        urls = {u for u, _ in texts}
        return [{"fact": f.fact, "source": f.source} for f in (out.facts if out else []) if f.source in urls]

    def classify(self, question: str, keys: dict[str, str]) -> str | None:
        listing = "\n".join(f"- {k}: {v}" for k, v in keys.items())
        out = self._small(
            f"An application form asks: \"{question}\"\nWhich of the applicant's saved answers is this question "
            f"asking for? Reply with one key, or none.\n{listing}", _Choice, 200)
        return out.key if out and out.key in keys else None

    def draft(self, request: dict[str, Any]) -> dict[str, Any]:
        facts = "\n".join(f"[{i}] {f['fact']} (source: {f['source']})" for i, f in enumerate(request["facts"])) or "(none)"
        parts = [
            f"Company: {request['company']}\nRole: {request['role']}",
            f"Question: {request['question']}" + (f"\nField help text: {request['description']}" if request["description"] else ""),
            f"Character limit: {request['limit']}" + (f"; word limit: {request['word_limit']}" if request.get("word_limit") else ""),
            f"<profile>\n{request['profile'] or '(empty)'}\n</profile>",
            f"<saved_answer key=\"{request['saved_answer_key']}\">\n{request['saved_answer']}\n</saved_answer>"
            if request.get("saved_answer") else "(no saved answer for this question)",
            f"<company_facts>\n{facts}\n</company_facts>",
            f"<job_description>\n{request['job'] or '(not available)'}\n</job_description>",
        ]
        if request.get("note"):
            parts.append(f"The applicant asked: {request['note']}")
        if request.get("too_long"):
            parts.append(f"Your previous draft was {request['too_long']} characters; write a shorter one that fits.")
        r = self.client.beta.messages.parse(
            model=self.model, max_tokens=4000, betas=[FALLBACK_BETA], fallbacks="default",
            output_config={"effort": "medium"}, output_format=_Draft, system=DRAFT_SYSTEM,
            messages=[{"role": "user", "content": "\n\n".join(parts)}])
        if r.stop_reason == "refusal" or r.parsed_output is None:
            return {"answer": "[NEEDS YOUR INPUT: Claude declined to draft this; write it yourself]", "used_fact_ids": []}
        return r.parsed_output.model_dump()

    def pick_bullets(self, job: str, bullets: list[str]) -> list[int]:
        listing = "\n".join(f"[{i}] {b}" for i, b in enumerate(bullets))
        out = self._small(f"Pick the 3-6 resume bullets that best match this job, best first. Return their ids.\n\n"
                          f"<job>\n{job}\n</job>\n\n<bullets>\n{listing}\n</bullets>", _Picks, 300)
        return out.bullet_ids if out else []

    def keywords(self, job: str) -> list[str]:
        out = self._small("List up to 20 skills, tools and technical keywords this job description asks for, as short "
                          f"phrases copied from the text.\n\n{job}", _Keywords, 600)
        return out.keywords if out else []
