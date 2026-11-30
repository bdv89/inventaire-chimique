"""Utility functions for the FastAPI app."""
from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import aiosqlite


def safe_path(base: Path, rel: str) -> Path:
    """Validate and resolve a relative path within a base directory.

    Raises ValueError if the path would escape the base directory.
    """
    rel = rel.lstrip("/\\")
    candidate = (base / rel).resolve()
    if not str(candidate).startswith(str(base.resolve())):
        raise ValueError("Unsafe path")
    return candidate


CAS_RE = re.compile(r"\b\d{2,7}-\d{2}-\d\b")


def validate_cas_checksum(cas: str) -> bool:
    """Validate CAS number checksum (last digit = sum(digit*pos) mod 10)."""
    clean = cas.replace("-", "")
    if not clean.isdigit() or len(clean) < 5:
        return False
    check_digit = int(clean[-1])
    total = sum(int(d) * (i + 1) for i, d in enumerate(reversed(clean[:-1])))
    return (total % 10) == check_digit


def parse_number(val: str | None) -> float:
    """Parse a number from a string, handling various formats."""
    if not val:
        return 0.0
    try:
        cleaned = re.sub(r"[^\d.,\-]", "", str(val))
        cleaned = cleaned.replace(",", ".")
        return float(cleaned) if cleaned else 0.0
    except (ValueError, TypeError):
        return 0.0


def build_match_query(q: str) -> str:
    """Build FTS5 MATCH query from search string."""
    tokens = [t for t in re.split(r"\s+", q.strip()) if t]
    if not tokens:
        return ""
    # Wrap each token in quotes to handle special chars (digits, apostrophes, etc.)
    safe_tokens = []
    for t in tokens:
        # Escape double quotes by doubling them
        safe = t.replace('"', '""')
        # Wrap in quotes for literal matching, add * for prefix
        safe_tokens.append(f'"{safe}"*')
    return " AND ".join(safe_tokens)


def load_columns(conn) -> list[str]:
    """Load column names from inventory table."""
    if hasattr(conn, 'execute'):
        # Sync sqlite3 connection
        return [row[1] for row in conn.execute("PRAGMA table_info(inventory)")]
    raise TypeError("Expected sqlite3 connection")


async def load_columns_async(db: "aiosqlite.Connection") -> list[str]:
    """Load column names from inventory table (async)."""
    async with db.execute("PRAGMA table_info(inventory)") as cursor:
        rows = await cursor.fetchall()
    return [row[1] for row in rows]


async def has_fts(db: "aiosqlite.Connection") -> bool:
    """Check if FTS5 index exists."""
    async with db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='inventory_fts'"
    ) as cursor:
        row = await cursor.fetchone()
    return row is not None


# Les sauvegardes sont assurees exclusivement par backup_db.py (tache planifiee
# InventoryBackup, deux fois par jour). L'ancienne `ensure_daily_backup`, declenchee
# a la premiere ecriture de la journee, a ete retiree le 2026-08-07 : elle copiait la
# base a chaud avec shutil.copy2 - instantane potentiellement incoherent en mode WAL -
# et sa retention de 7 rognait celle de 14 du script fiable. backup_db.py fait mieux
# sur les trois points : VACUUM INTO, integrity_check, copie hors-machine.


def extract_sds_info(pdf_path: Path) -> dict:
    """Extract CAS number and product name from SDS PDF (Section 1).

    Returns dict with keys: cas_number, product_name, raw_text (first 2 pages)
    """
    result = {"cas_number": None, "product_name": None, "raw_text": ""}

    try:
        import pdfplumber
    except ImportError:
        print("Warning: pdfplumber not available, using filename-based extraction only")
        return result

    try:
        with pdfplumber.open(pdf_path) as pdf:
            # Extract text from first 2 pages (Section 1 is typically on page 1)
            text = ""
            for page in pdf.pages[:2]:
                page_text = page.extract_text() or ""
                text += page_text + "\n"

            result["raw_text"] = text

            # Extract CAS numbers - look for patterns like "CAS: 7732-18-5" or just "7732-18-5"
            cas_patterns = [
                r'(?:CAS|CAS-Nr|CAS\s*No\.?|CAS\s*Number)\s*[:\-]?\s*(\d{2,7}-\d{2}-\d)\b',
                r'\b(\d{2,7}-\d{2}-\d)\b',
            ]

            cas_candidates = []
            for pattern in cas_patterns:
                matches = re.findall(pattern, text, re.IGNORECASE)
                for match in matches:
                    if validate_cas_checksum(match):
                        cas_candidates.append(match)

            if cas_candidates:
                # Prefer CAS from explicit CAS label
                result["cas_number"] = cas_candidates[0]

            # Extract product name - look for common SDS Section 1 patterns
            name_patterns = [
                r'(?:Product\s*(?:name|identifier)|Nom\s*(?:du\s*)?produit|Trade\s*name|Substance)\s*[:\-]?\s*([^\n]+)',
                r'(?:1\.1[.\s]*|SECTION\s*1[:\s]*)[^\n]*\n\s*(?:Product\s*(?:name|identifier)[:\s]*)?([^\n]+)',
            ]

            for pattern in name_patterns:
                match = re.search(pattern, text, re.IGNORECASE)
                if match:
                    name = match.group(1).strip()
                    # Clean up common noise
                    name = re.sub(r'\s+', ' ', name)
                    if len(name) > 3 and len(name) < 200:
                        result["product_name"] = name
                        break

    except Exception as e:
        print(f"Error parsing SDS PDF: {e}")

    return result
