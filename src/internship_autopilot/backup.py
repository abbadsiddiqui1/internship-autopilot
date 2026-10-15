"""Daily database backup to data/backups/ (SPEC §8), keeping the newest 30."""
import sqlite3
from datetime import datetime
from pathlib import Path

from .config import Config


def backup(cfg: Config, now: datetime | None = None) -> Path:
    src = cfg.path("database")
    if not src.exists():
        raise FileNotFoundError(f"No database at {src}")
    out_dir = cfg.path("backups_dir")
    out_dir.mkdir(parents=True, exist_ok=True)
    dest = out_dir / f"autopilot-{(now or datetime.now()):%Y-%m-%d}.db"
    with sqlite3.connect(src) as s, sqlite3.connect(dest) as d:
        s.backup(d)  # consistent copy even while the server is writing
    keep = int(cfg.raw.get("backups_keep", 30))
    for old in sorted(out_dir.glob("autopilot-*.db"))[:-keep]:
        old.unlink()
    return dest
