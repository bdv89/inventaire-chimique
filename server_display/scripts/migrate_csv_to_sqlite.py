#!/usr/bin/env python3
"""Migrate inventory.csv to SQLite with FTS5 for fast search."""
from __future__ import annotations

import argparse
import csv
import os
import sqlite3
from pathlib import Path


def normalize_columns(columns: list[str]) -> list[str]:
    # Keep exact column names; SQLite allows spaces if quoted.
    return [c.strip() for c in columns]


def create_schema(conn: sqlite3.Connection, columns: list[str], fts_columns: list[str]) -> None:
    col_defs = ", ".join([f"\"{c}\" TEXT" for c in columns])
    conn.execute("DROP TABLE IF EXISTS inventory")
    # Add version and deleted_at columns for edit support
    conn.execute(f"CREATE TABLE inventory ({col_defs}, version INTEGER DEFAULT 1, deleted_at TEXT)")

    # FTS5 virtual table for fast text search
    conn.execute("DROP TABLE IF EXISTS inventory_fts")
    fts_cols = ", ".join([f"\"{c}\"" for c in fts_columns])
    conn.execute(
        "CREATE VIRTUAL TABLE inventory_fts USING fts5("
        f"{fts_cols}, content='inventory', content_rowid='rowid')"
    )

    # Edit log table for audit trail
    conn.execute("DROP TABLE IF EXISTS edit_log")
    conn.execute("""
        CREATE TABLE edit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            inventory_rowid INTEGER NOT NULL,
            action TEXT NOT NULL,
            field_changes TEXT,
            user_ip TEXT,
            timestamp TEXT DEFAULT (datetime('now'))
        )
    """)


def insert_rows(
    conn: sqlite3.Connection,
    columns: list[str],
    fts_columns: list[str],
    rows: list[list[str]],
) -> None:
    placeholders = ", ".join(["?"] * len(columns))
    col_list = ", ".join([f"\"{c}\"" for c in columns])
    conn.executemany(
        f"INSERT INTO inventory ({col_list}) VALUES ({placeholders})",
        rows,
    )

    # Populate FTS table from inventory in one pass
    fts_col_list = ", ".join([f"\"{c}\"" for c in fts_columns])
    conn.execute(
        f"INSERT INTO inventory_fts(rowid, {fts_col_list}) "
        f"SELECT rowid, {fts_col_list} FROM inventory"
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--csv", default="inventory.csv")
    parser.add_argument("--db", default="inventory.sqlite")
    parser.add_argument("--delimiter", default=";")
    parser.add_argument("--fts-columns", default="")
    args = parser.parse_args()

    csv_path = Path(args.csv)
    if not csv_path.exists():
        raise SystemExit(f"CSV not found: {csv_path}")

    with csv_path.open("r", newline="", encoding="utf-8", errors="ignore") as f:
        reader = csv.reader(f, delimiter=args.delimiter)
        columns = normalize_columns(next(reader))
        rows = [row for row in reader]

    # Default FTS columns: text-ish fields
    default_fts = [
        "cas_numbers",
        "product_name_complete",
        "chemical_name",
        "iupac_name",
        "place",
        "hazard_statements",
        "hazard_statements_text",
        "precautionary_statements",
        "precautionary_statements_text",
        "signal_words",
        "pictograms",
        "other identifiers",
        "code_produit",
    ]
    if args.fts_columns:
        fts_columns = [c.strip() for c in args.fts_columns.split(",") if c.strip()]
    else:
        fts_columns = [c for c in default_fts if c in columns]

    if not fts_columns:
        raise SystemExit("No FTS columns resolved. Provide --fts-columns.")

    db_path = Path(args.db)
    if db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        create_schema(conn, columns, fts_columns)
        insert_rows(conn, columns, fts_columns, rows)
        conn.commit()
    finally:
        conn.close()

    print(f"OK: {db_path} ({len(rows)} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
