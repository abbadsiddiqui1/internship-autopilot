"""Load config.yaml and resolve its paths against the project root."""
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = PROJECT_ROOT / "config.yaml"

REQUIRED_KEYS = ("simplify_repo", "easy_repo", "database", "server", "systems", "models")


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    root: Path
    raw: dict[str, Any]

    def path(self, key: str) -> Path:
        return self.root / self.raw[key]

    @property
    def easy_systems(self) -> set[str]:
        return set(self.raw["systems"]["easy_apply"])


def load_config(path: Path | None = None) -> Config:
    """config.yaml, or the file named by INTERN_CONFIG (tests and the Playwright server use their own)."""
    path = path or Path(os.environ.get("INTERN_CONFIG") or CONFIG_PATH).resolve()
    raw = yaml.safe_load(path.read_text())
    missing = [k for k in REQUIRED_KEYS if k not in raw]
    if missing:
        raise ConfigError(f"{path} is missing keys: {', '.join(missing)}")
    overlap = set(raw["systems"]["easy_apply"]) & set(raw["systems"]["everything_else"])
    if overlap:
        raise ConfigError(f"systems listed in both sections: {', '.join(sorted(overlap))}")
    return Config(root=path.parent, raw=raw)
