#!/usr/bin/env python3
"""Add free-text columns 'reference_person' and 'project_name' to inventory.

Ad-hoc migration (no migration framework in this project), mirroring how
'hint' and 'storage' were added: a plain ALTER TABLE ADD COLUMN.

Idempotent: existing columns are skipped, so re-running is safe.
A timestamped backup copy of the DB is made before any change.
"""
from __future__ import annotations

import argparse
import shutil
import sqlite3
import time
from pathlib import Path


NEW_COLUMNS = ["reference_person", "project_name"]


def existing_columns(conn: sqlite3.Connection) -> set[str]:
    return {row[1] for row in conn.execute("PRAGMA table_info(inventory)")}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="inventory.sqlite", help="Inventory SQLite database path")
    parser.add_argument("--no-backup", action="store_true", help="Skip the safety backup copy")
    args = parser.parse_args()

    db_path = Path(args.db)
    if not db_path.exists():
        raise SystemExit(f"Database not found: {db_path}")

    if not args.no_backup:
        stamp = time.strftime("%Y%m%d_%H%M%S")
        backup_path = db_path.with_name(f"{db_path.stem}.pre-refproj-{stamp}{db_path.suffix}")
        shutil.copy2(db_path, backup_path)
        print(f"Backup created: {backup_path}")

    conn = sqlite3.connect(db_path)
    try:
        present = existing_columns(conn)
        for col in NEW_COLUMNS:
            if col in present:
                print(f"Column already present, skipped: {col}")
                continue
            conn.execute(f'ALTER TABLE inventory ADD COLUMN "{col}" TEXT')
            print(f"Column added: {col}")
        conn.commit()

        final = existing_columns(conn)
        missing = [c for c in NEW_COLUMNS if c not in final]
        if missing:
            raise SystemExit(f"Migration failed, columns missing: {missing}")
        print("OK — columns present:", ", ".join(NEW_COLUMNS))
    finally:
        conn.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
