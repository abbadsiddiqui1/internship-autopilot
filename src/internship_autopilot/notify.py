"""Notifications after a sync (filled in by Phase 5)."""
import sqlite3

from .config import Config


def after_sync(cfg: Config, conn: sqlite3.Connection, result: object) -> None:
    return None
