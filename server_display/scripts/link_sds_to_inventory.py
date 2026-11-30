#!/usr/bin/env python3
"""Populate sds_path in an inventory CSV from local SDS files."""
from __future__ import annotations

import argparse
import csv
import re
from pathlib import Path


CAS_RE = re.compile(r"\b\d{2,7}-\d{2}-\d\b")


def first_cas(value: str) -> str:
    match = CAS_RE.search(value or "")
    return match.group(0) if match else ""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--inventory", default="inventory.csv", help="Input inventory CSV path")
    parser.add_argument(
        "--sds-dir",
        default="SDS",
        help="Directory that contains <CAS>-SDS.pdf files",
    )
    parser.add_argument(
        "--output",
        default="",
        help="Optional output CSV path (default: overwrite --inventory)",
    )
    args = parser.parse_args()

    inventory_path = Path(args.inventory)
    if not inventory_path.exists():
        raise SystemExit(f"CSV not found: {inventory_path}")

    sds_dir = Path(args.sds_dir)
    output_path = Path(args.output) if args.output else inventory_path

    with inventory_path.open("r", newline="", encoding="utf-8", errors="ignore") as f:
        reader = csv.DictReader(f, delimiter=";")
        if not reader.fieldnames:
            raise SystemExit("CSV has no header.")
        fieldnames = list(reader.fieldnames)
        if "sds_path" not in fieldnames:
            fieldnames.append("sds_path")
        rows = list(reader)

    linked = 0
    for row in rows:
        cas = first_cas(row.get("cas_numbers", ""))
        if not cas:
            row["sds_path"] = row.get("sds_path", "")
            continue
        pdf = sds_dir / f"{cas}-SDS.pdf"
        if pdf.exists():
            row["sds_path"] = str(Path("SDS") / pdf.name)
            linked += 1
        else:
            row["sds_path"] = row.get("sds_path", "")

    with output_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter=";")
        writer.writeheader()
        writer.writerows(rows)

    print(f"OK: {output_path} ({linked} rows linked)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
