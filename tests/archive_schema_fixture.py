"""Build a legacy version archive from a current synthetic SQLite fixture."""

import sqlite3

from custom_components.ninebot.archive_membership import COLUMNS as MEMBERSHIP_COLUMNS
from custom_components.ninebot.month_payloads import supported


def set_legacy_version(db: sqlite3.Connection, version: int) -> None:
    if version < 9 and supported(db):
        if db.execute("PRAGMA table_info(archive_evidence)").fetchone():
            db.execute("DROP INDEX archive_month_receipts")
            db.execute("ALTER TABLE archive_evidence DROP COLUMN receipt_scope")
        for table in ("month_sources", "archive_evidence"):
            if not db.execute(f"PRAGMA table_info({table})").fetchone():
                continue
            db.execute(
                f"UPDATE {table} SET body=(SELECT body FROM month_payloads WHERE id=payload_key)"
                " WHERE payload_key IS NOT NULL"
            )
            db.execute(f"DROP INDEX {table}_payload")
            db.execute(f"ALTER TABLE {table} DROP COLUMN payload_key")
        db.execute("DROP TABLE month_payloads")
    if version < 8:
        for table in MEMBERSHIP_COLUMNS:
            db.execute(f"DROP TABLE IF EXISTS {table}")
    db.execute(f"PRAGMA user_version={int(version)}")
