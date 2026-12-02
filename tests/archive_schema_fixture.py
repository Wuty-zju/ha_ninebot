"""Build a pre-membership archive from a current synthetic SQLite fixture."""

import sqlite3

from custom_components.ninebot.archive_membership import COLUMNS


def set_legacy_version(db: sqlite3.Connection, version: int) -> None:
    for table in COLUMNS:
        db.execute(f"DROP TABLE IF EXISTS {table}")
    db.execute(f"PRAGMA user_version={int(version)}")
