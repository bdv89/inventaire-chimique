#!/usr/bin/env python3
"""Local inventory server with SQLite + live search + editing."""
from __future__ import annotations

import argparse
import base64
import cgi
import json
import os
import re
import shutil
import sqlite3
from datetime import datetime
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import mimetypes
from pathlib import Path
from urllib.parse import parse_qs, urlparse

# Upload configuration
MAX_UPLOAD_SIZE = 1024 * 1024 * 1024  # 1 GB
MAX_SDS_SIZE = 100 * 1024 * 1024  # 100 MB for SDS PDFs
ALLOWED_VIDEO_EXT = {".mp4", ".mov", ".avi", ".webm", ".mkv", ".m4v"}

# Edit configuration (set by main())
EDIT_PASSWORD: str = ""
BACKUP_DIR: Path | None = None
BACKUP_KEEP: int = 7
_backup_done_today: set[str] = set()  # Track which days have been backed up


def ensure_daily_backup(db_path: Path) -> None:
    """Create a daily backup if not already done today."""
    if not BACKUP_DIR:
        return
    today = datetime.now().strftime("%Y%m%d")
    if today in _backup_done_today:
        return

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    backup_path = BACKUP_DIR / f"inventory_{today}.sqlite"

    if not backup_path.exists():
        shutil.copy2(db_path, backup_path)
        print(f"Backup created: {backup_path}")

        # Cleanup old backups
        backups = sorted(BACKUP_DIR.glob("inventory_*.sqlite"), reverse=True)
        for old_backup in backups[BACKUP_KEEP:]:
            old_backup.unlink()
            print(f"Deleted old backup: {old_backup}")

    _backup_done_today.add(today)

# Metrics module
from metrics import (
    init_metrics_db,
    log_request,
    log_search,
    log_sds_access,
    get_summary,
    get_daily_stats,
    get_daily_totals,
    get_top_searches,
    get_top_sds,
)


def load_columns(conn: sqlite3.Connection) -> list[str]:
    return [row[1] for row in conn.execute("PRAGMA table_info(inventory)")]


def has_fts(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='inventory_fts'"
    ).fetchone()
    return row is not None


def build_match_query(q: str) -> str:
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


def safe_path(base: Path, rel: str) -> Path:
    # Disallow path traversal
    rel = rel.lstrip("/\\")
    candidate = (base / rel).resolve()
    if not str(candidate).startswith(str(base.resolve())):
        raise ValueError("Unsafe path")
    return candidate


def validate_cas_checksum(cas: str) -> bool:
    """Validate CAS number checksum (last digit = sum(digit*pos) mod 10)."""
    clean = cas.replace("-", "")
    if not clean.isdigit() or len(clean) < 5:
        return False
    check_digit = int(clean[-1])
    total = sum(int(d) * (i + 1) for i, d in enumerate(reversed(clean[:-1])))
    return (total % 10) == check_digit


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
                r'(?:CAS|CAS-Nr|CAS\s*No\.?|CAS\s*Number)\s*[:\-]?\s*(\d{2,7}-\d{2}-\d)',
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


class InventoryHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, db_path: Path, sds_root: Path, **kwargs):
        self.db_path = db_path
        self.sds_root = sds_root
        super().__init__(*args, directory=str(Path(__file__).parent / "static"), **kwargs)

    def end_headers(self):
        # Disable caching for all static files
        self.send_header('Cache-Control', 'no-cache, no-store, must-revalidate')
        self.send_header('Pragma', 'no-cache')
        self.send_header('Expires', '0')
        super().end_headers()

    def check_edit_auth(self) -> bool:
        """Check if request has valid edit credentials (HTTP Basic Auth)."""
        if not EDIT_PASSWORD:
            return False  # No password configured = editing disabled

        auth_header = self.headers.get("Authorization", "")
        if not auth_header.startswith("Basic "):
            return False

        try:
            credentials = base64.b64decode(auth_header[6:]).decode("utf-8")
            _, password = credentials.split(":", 1)
            return password == EDIT_PASSWORD
        except Exception:
            return False

    def require_edit_auth(self) -> bool:
        """Check auth and send 401 if failed. Returns True if authorized."""
        if self.check_edit_auth():
            return True
        self.send_response(HTTPStatus.UNAUTHORIZED)
        self.send_header("WWW-Authenticate", 'Basic realm="Inventory Edit"')
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        client_ip = self.client_address[0] if self.client_address else None

        # Ensure daily backup on any request
        ensure_daily_backup(self.db_path)

        # Edit status endpoint (is editing enabled?)
        if parsed.path == "/api/edit-enabled":
            return self.write_json({"enabled": bool(EDIT_PASSWORD)})

        # Single inventory row
        if parsed.path.startswith("/api/inventory/"):
            return self.handle_get_inventory_row(parsed.path)

        # Metrics endpoints (no logging to avoid recursion)
        if parsed.path == "/api/metrics/summary":
            return self.handle_metrics_summary()
        if parsed.path == "/api/metrics/daily":
            return self.handle_metrics_daily(parsed.query)
        if parsed.path == "/api/metrics/top-searches":
            return self.handle_metrics_top_searches(parsed.query)
        if parsed.path == "/api/metrics/top-sds":
            return self.handle_metrics_top_sds(parsed.query)

        # Log all other requests
        if parsed.path == "/api/columns":
            log_request("/api/columns", client_ip)
            return self.handle_columns()
        if parsed.path == "/api/search":
            log_request("/api/search", client_ip)
            return self.handle_search(parsed.query)
        if parsed.path == "/api/icpe-summary":
            log_request("/api/icpe-summary", client_ip)
            return self.handle_icpe_summary()
        if parsed.path == "/api/icpe-summary-by-place":
            log_request("/api/icpe-summary-by-place", client_ip)
            return self.handle_icpe_summary_by_place()
        if parsed.path == "/api/export":
            log_request("/api/export", client_ip)
            return self.handle_export(parsed.query)
        if parsed.path.startswith("/sds/"):
            log_request("/sds", client_ip)
            return self.handle_sds(parsed.path)

        # Static files (page views)
        if parsed.path in ("/", "/index.html"):
            log_request("/", client_ip)
        elif parsed.path == "/icpe.html":
            log_request("/icpe.html", client_ip)
        elif parsed.path == "/metrics.html":
            log_request("/metrics.html", client_ip)

        return super().do_GET()

    def do_POST(self):  # noqa: N802
        """Handle POST requests for file uploads and inventory creation."""
        parsed = urlparse(self.path)
        if parsed.path == "/api/upload":
            return self.handle_upload()
        if parsed.path == "/api/upload-sds":
            return self.handle_upload_sds()
        if parsed.path == "/api/inventory":
            return self.handle_create_inventory()
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_PUT(self):  # noqa: N802
        """Handle PUT requests for inventory updates."""
        parsed = urlparse(self.path)
        # /api/inventory/<rowid>
        if parsed.path.startswith("/api/inventory/"):
            return self.handle_update_inventory(parsed.path)
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_DELETE(self):  # noqa: N802
        """Handle DELETE requests for inventory soft-delete."""
        parsed = urlparse(self.path)
        # /api/inventory/<rowid>
        if parsed.path.startswith("/api/inventory/"):
            return self.handle_delete_inventory(parsed.path)
        self.send_error(HTTPStatus.NOT_FOUND)

    def _read_json_body(self) -> dict | None:
        """Read and parse JSON from request body."""
        try:
            content_length = int(self.headers.get("Content-Length", 0))
            if content_length == 0:
                return {}
            raw = self.rfile.read(content_length)
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return None

    def _log_edit(self, conn: sqlite3.Connection, rowid: int, action: str, changes: dict) -> None:
        """Log an edit action to the edit_log table."""
        client_ip = self.client_address[0] if self.client_address else None
        conn.execute(
            "INSERT INTO edit_log (inventory_rowid, action, field_changes, user_ip) VALUES (?, ?, ?, ?)",
            (rowid, action, json.dumps(changes, ensure_ascii=False), client_ip),
        )

    def _sync_fts_row(self, conn: sqlite3.Connection, rowid: int) -> None:
        """Sync a single row to the FTS index."""
        # Get FTS columns
        fts_info = conn.execute("PRAGMA table_info(inventory_fts)").fetchall()
        fts_cols = [row[1] for row in fts_info if row[1] != "rowid"]

        # Delete old FTS entry
        conn.execute("DELETE FROM inventory_fts WHERE rowid = ?", (rowid,))

        # Re-insert from inventory (if not deleted)
        row = conn.execute(
            f"SELECT rowid, {', '.join(f'\"{c}\"' for c in fts_cols)} FROM inventory WHERE rowid = ? AND deleted_at IS NULL",
            (rowid,),
        ).fetchone()
        if row:
            placeholders = ", ".join(["?"] * (len(fts_cols) + 1))
            conn.execute(
                f"INSERT INTO inventory_fts (rowid, {', '.join(f'\"{c}\"' for c in fts_cols)}) VALUES ({placeholders})",
                row,
            )

    def handle_get_inventory_row(self, path: str):
        """GET /api/inventory/<rowid> - get single row."""
        try:
            rowid = int(path.split("/")[-1])
        except ValueError:
            return self.send_error(HTTPStatus.BAD_REQUEST)

        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT rowid, * FROM inventory WHERE rowid = ? AND deleted_at IS NULL",
                (rowid,),
            ).fetchone()

        if not row:
            return self.send_error(HTTPStatus.NOT_FOUND)

        return self.write_json({"row": dict(row)})

    def handle_create_inventory(self):
        """POST /api/inventory - create new row."""
        if not self.require_edit_auth():
            return

        data = self._read_json_body()
        if data is None:
            return self.write_json({"success": False, "error": "Invalid JSON"})

        with sqlite3.connect(self.db_path) as conn:
            columns = load_columns(conn)
            # Filter to valid columns only (exclude version, deleted_at)
            editable_cols = [c for c in columns if c not in ("version", "deleted_at")]
            insert_cols = [c for c in data.keys() if c in editable_cols]

            if not insert_cols:
                return self.write_json({"success": False, "error": "No valid fields"})

            col_list = ", ".join(f'"{c}"' for c in insert_cols)
            placeholders = ", ".join(["?"] * len(insert_cols))
            values = [data.get(c, "") for c in insert_cols]

            cursor = conn.execute(
                f"INSERT INTO inventory ({col_list}, version) VALUES ({placeholders}, 1)",
                values,
            )
            new_rowid = cursor.lastrowid

            # Log the creation
            self._log_edit(conn, new_rowid, "create", data)

            # Sync FTS
            self._sync_fts_row(conn, new_rowid)

            conn.commit()

        return self.write_json({"success": True, "rowid": new_rowid})

    def handle_update_inventory(self, path: str):
        """PUT /api/inventory/<rowid> - update row."""
        if not self.require_edit_auth():
            return

        try:
            rowid = int(path.split("/")[-1])
        except ValueError:
            return self.send_error(HTTPStatus.BAD_REQUEST)

        data = self._read_json_body()
        if data is None:
            return self.write_json({"success": False, "error": "Invalid JSON"})

        expected_version = data.pop("_version", None)

        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row

            # Check row exists and version matches
            current = conn.execute(
                "SELECT rowid, * FROM inventory WHERE rowid = ? AND deleted_at IS NULL",
                (rowid,),
            ).fetchone()

            if not current:
                return self.write_json({"success": False, "error": "Row not found"})

            current_version = current["version"] or 1
            if expected_version is not None and current_version != expected_version:
                return self.write_json({
                    "success": False,
                    "error": "Version conflict - row was modified",
                    "current_version": current_version,
                })

            # Filter to valid editable columns
            columns = load_columns(conn)
            editable_cols = [c for c in columns if c not in ("version", "deleted_at")]
            update_cols = [c for c in data.keys() if c in editable_cols]

            if not update_cols:
                return self.write_json({"success": False, "error": "No valid fields to update"})

            # Build changes dict (old -> new)
            changes = {}
            for col in update_cols:
                old_val = current[col]
                new_val = data[col]
                if old_val != new_val:
                    changes[col] = [old_val, new_val]

            if not changes:
                return self.write_json({"success": True, "message": "No changes", "rowid": rowid})

            # Build UPDATE statement
            set_clause = ", ".join(f'"{c}" = ?' for c in changes.keys())
            values = [data[c] for c in changes.keys()]
            values.append(rowid)

            conn.execute(
                f"UPDATE inventory SET {set_clause}, version = version + 1 WHERE rowid = ?",
                values,
            )

            # Log the update
            self._log_edit(conn, rowid, "update", changes)

            # Sync FTS
            self._sync_fts_row(conn, rowid)

            conn.commit()

        return self.write_json({
            "success": True,
            "rowid": rowid,
            "updated_fields": list(changes.keys()),
            "new_version": current_version + 1,
        })

    def handle_delete_inventory(self, path: str):
        """DELETE /api/inventory/<rowid> - soft delete row."""
        if not self.require_edit_auth():
            return

        try:
            rowid = int(path.split("/")[-1])
        except ValueError:
            return self.send_error(HTTPStatus.BAD_REQUEST)

        with sqlite3.connect(self.db_path) as conn:
            # Check row exists
            current = conn.execute(
                "SELECT rowid FROM inventory WHERE rowid = ? AND deleted_at IS NULL",
                (rowid,),
            ).fetchone()

            if not current:
                return self.write_json({"success": False, "error": "Row not found"})

            # Soft delete
            now = datetime.now().isoformat()
            conn.execute(
                "UPDATE inventory SET deleted_at = ? WHERE rowid = ?",
                (now, rowid),
            )

            # Log the deletion
            self._log_edit(conn, rowid, "delete", {"deleted_at": now})

            # Remove from FTS
            conn.execute("DELETE FROM inventory_fts WHERE rowid = ?", (rowid,))

            conn.commit()

        return self.write_json({"success": True, "rowid": rowid})

    def handle_upload(self):
        """Handle video file upload."""
        # Check content length
        content_length = int(self.headers.get("Content-Length", 0))
        if content_length > MAX_UPLOAD_SIZE:
            return self.write_json({
                "success": False,
                "error": f"Fichier trop volumineux (max {MAX_UPLOAD_SIZE // (1024*1024)} MB)"
            })

        # Check content type
        content_type = self.headers.get("Content-Type", "")
        if "multipart/form-data" not in content_type:
            return self.write_json({
                "success": False,
                "error": "Format invalide (multipart/form-data requis)"
            })

        try:
            # Parse multipart form data
            form = cgi.FieldStorage(
                fp=self.rfile,
                headers=self.headers,
                environ={
                    "REQUEST_METHOD": "POST",
                    "CONTENT_TYPE": content_type,
                    "CONTENT_LENGTH": str(content_length),
                }
            )

            # Get file and destination
            if "file" not in form:
                return self.write_json({"success": False, "error": "Aucun fichier fourni"})

            file_item = form["file"]
            if not file_item.filename:
                return self.write_json({"success": False, "error": "Nom de fichier manquant"})

            destination = form.getvalue("destination", "Chemicals_IN")

            # Validate destination (security)
            if destination not in ("Chemicals_IN", "Chemicals_OUT"):
                return self.write_json({"success": False, "error": "Destination invalide"})

            # Validate extension
            ext = Path(file_item.filename).suffix.lower()
            if ext not in ALLOWED_VIDEO_EXT:
                return self.write_json({
                    "success": False,
                    "error": f"Extension non autorisée: {ext}"
                })

            # Create destination folder if needed
            dest_folder = Path(__file__).parent / destination
            dest_folder.mkdir(exist_ok=True)

            # Generate filename with timestamp
            timestamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
            safe_name = re.sub(r"[^\w\-.]", "_", file_item.filename)
            final_name = f"{timestamp}_{safe_name}"
            final_path = dest_folder / final_name

            # Save file
            with open(final_path, "wb") as f:
                # Read in chunks to handle large files
                while True:
                    chunk = file_item.file.read(8192)
                    if not chunk:
                        break
                    f.write(chunk)

            size_mb = round(final_path.stat().st_size / (1024 * 1024), 2)
            print(f"Upload: {final_name} ({size_mb} MB) -> {destination}")

            return self.write_json({
                "success": True,
                "filename": final_name,
                "destination": destination,
                "size_mb": size_mb
            })

        except Exception as e:
            print(f"Upload error: {e}")
            return self.write_json({"success": False, "error": str(e)})

    def handle_upload_sds(self):
        """Handle SDS PDF upload with automatic parsing and inventory linking."""
        # Check content length
        content_length = int(self.headers.get("Content-Length", 0))
        if content_length > MAX_SDS_SIZE:
            return self.write_json({
                "success": False,
                "error": f"Fichier trop volumineux (max {MAX_SDS_SIZE // (1024*1024)} MB)"
            })

        # Check content type
        content_type = self.headers.get("Content-Type", "")
        if "multipart/form-data" not in content_type:
            return self.write_json({
                "success": False,
                "error": "Format invalide (multipart/form-data requis)"
            })

        try:
            # Parse multipart form data
            form = cgi.FieldStorage(
                fp=self.rfile,
                headers=self.headers,
                environ={
                    "REQUEST_METHOD": "POST",
                    "CONTENT_TYPE": content_type,
                    "CONTENT_LENGTH": str(content_length),
                }
            )

            # Get file
            if "file" not in form:
                return self.write_json({"success": False, "error": "Aucun fichier fourni"})

            file_item = form["file"]
            if not file_item.filename:
                return self.write_json({"success": False, "error": "Nom de fichier manquant"})

            # Validate extension
            ext = Path(file_item.filename).suffix.lower()
            if ext != ".pdf":
                return self.write_json({
                    "success": False,
                    "error": f"Extension non autorisee: {ext} (PDF requis)"
                })

            # Create SDS folder if needed
            sds_folder = self.sds_root / "SDS"
            sds_folder.mkdir(exist_ok=True)

            # Save to temp file first for parsing
            import tempfile
            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
                while True:
                    chunk = file_item.file.read(8192)
                    if not chunk:
                        break
                    tmp.write(chunk)
                tmp_path = Path(tmp.name)

            # Parse SDS to extract CAS and product name
            sds_info = extract_sds_info(tmp_path)
            cas_number = sds_info.get("cas_number")
            product_name = sds_info.get("product_name")

            # Get original filename without extension for fallback
            original_name = Path(file_item.filename).stem
            # Remove common suffixes
            original_name_clean = re.sub(r'[-_]?SDS$', '', original_name, flags=re.IGNORECASE).strip()

            # If no CAS found from parsing, try to extract from filename
            if not cas_number:
                # Try pattern like "7732-18-5-SDS.pdf" or "7732-18-5.pdf"
                match = re.match(r'^([\d-]+)(?:-SDS)?\.pdf$', file_item.filename, re.IGNORECASE)
                if match and validate_cas_checksum(match.group(1)):
                    cas_number = match.group(1)

            # Determine identifier and final filename
            if cas_number:
                # CAS-based naming
                identifier = cas_number
                final_name = f"{cas_number}-SDS.pdf"
                search_mode = "cas"
            else:
                # Name-based naming (for products without CAS)
                # Sanitize filename: keep alphanumeric, spaces, hyphens, underscores
                safe_name = re.sub(r'[^\w\s\-]', '', original_name_clean)
                safe_name = re.sub(r'\s+', '_', safe_name.strip())
                if not safe_name:
                    safe_name = f"SDS_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
                identifier = original_name_clean  # Keep original for display/search
                final_name = f"{safe_name}-SDS.pdf"
                search_mode = "name"

            final_path = sds_folder / final_name

            # Check if file already exists
            file_existed = final_path.exists()
            if file_existed:
                # Backup existing file
                backup_name = f"{Path(final_name).stem}.backup.{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
                shutil.copy2(final_path, sds_folder / backup_name)

            # Move temp file to final location
            shutil.move(str(tmp_path), str(final_path))

            size_mb = round(final_path.stat().st_size / (1024 * 1024), 2)
            print(f"SDS Upload: {final_name} ({size_mb} MB) - CAS: {cas_number}, Product: {product_name or identifier}")

            # Check if product exists in inventory and update sds_path
            matched_products = []
            with sqlite3.connect(self.db_path) as conn:
                conn.row_factory = sqlite3.Row

                if search_mode == "cas":
                    # Search by CAS number
                    rows = conn.execute(
                        "SELECT rowid, cas_numbers, product_name_complete, sds_path FROM inventory WHERE deleted_at IS NULL AND cas_numbers LIKE ?",
                        (f"%{cas_number}%",)
                    ).fetchall()
                else:
                    # Search by product name (case-insensitive, partial match)
                    search_term = f"%{identifier}%"
                    rows = conn.execute(
                        "SELECT rowid, cas_numbers, product_name_complete, sds_path FROM inventory WHERE deleted_at IS NULL AND (product_name_complete LIKE ? COLLATE NOCASE OR chemical_name LIKE ? COLLATE NOCASE)",
                        (search_term, search_term)
                    ).fetchall()

                for row in rows:
                    matched_products.append({
                        "rowid": row["rowid"],
                        "product_name": row["product_name_complete"] or "",
                        "cas_numbers": row["cas_numbers"] or "",
                        "had_sds": bool(row["sds_path"])
                    })

                # Update sds_path for all matching products
                if matched_products:
                    sds_rel_path = f"SDS/{final_name}"
                    rowids = [p["rowid"] for p in matched_products]
                    placeholders = ",".join("?" * len(rowids))
                    conn.execute(
                        f"UPDATE inventory SET sds_path = ? WHERE rowid IN ({placeholders})",
                        [sds_rel_path] + rowids
                    )
                    conn.commit()

            return self.write_json({
                "success": True,
                "filename": final_name,
                "cas_number": cas_number,
                "product_name": product_name or identifier,
                "search_mode": search_mode,
                "size_mb": size_mb,
                "replaced_existing": file_existed,
                "matched_products": matched_products,
                "products_linked": len(matched_products)
            })

        except Exception as e:
            print(f"SDS Upload error: {e}")
            import traceback
            traceback.print_exc()
            return self.write_json({"success": False, "error": str(e)})

    def handle_columns(self):
        with sqlite3.connect(self.db_path) as conn:
            columns = load_columns(conn)
        return self.write_json({"columns": columns})

    def handle_icpe_summary(self):
        """Calculate ICPE summary totals by hazard category."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                'SELECT pictograms, hazard_statements, "mass (g)", "volume (l)" FROM inventory WHERE deleted_at IS NULL'
            ).fetchall()

        # Initialize counters
        summary = {
            "flash_lt_0": {"volume_l": 0.0, "count": 0, "label": "Point éclair < 0°C (H224)"},
            "flash_lt_55": {"volume_l": 0.0, "count": 0, "label": "Point éclair < 55°C (H224/H225/H226)"},
            "very_toxic": {"mass_kg": 0.0, "count": 0, "label": "Très toxique (GHS06 + H300/H310/H330)"},
            "toxic": {"mass_kg": 0.0, "count": 0, "label": "Toxique (GHS06 + H301/H311/H331)"},
            "oxidizer": {"mass_kg": 0.0, "count": 0, "label": "Comburant (GHS03)"},
            "env_hazard": {"mass_kg": 0.0, "count": 0, "label": "Dangereux environnement (GHS09)"},
            "corrosive_irritant": {"mass_kg": 0.0, "count": 0, "label": "Corrosif, Irritant, Nocif (GHS05/GHS07)"},
        }

        # H-codes for classification
        very_toxic_h = {"H300", "H310", "H330"}
        toxic_h = {"H301", "H311", "H331"}
        flash_lt_0_h = {"H224"}
        flash_lt_55_h = {"H224", "H225", "H226"}

        for row in rows:
            pictos_raw = (row["pictograms"] or "").upper()
            h_raw = (row["hazard_statements"] or "").upper()
            mass_g = self._parse_number(row["mass (g)"])
            volume_l = self._parse_number(row["volume (l)"])
            mass_kg = mass_g / 1000.0 if mass_g else 0.0

            # Parse pictograms
            pictos = set()
            for tok in re.split(r"[,;|]", pictos_raw):
                m = re.search(r"GHS0*(\d{1,2})", tok)
                if m:
                    pictos.add(f"GHS{m.group(1).zfill(2)}")

            # Parse H-codes
            h_codes = set()
            for tok in re.split(r"[,;|]", h_raw):
                tok = tok.strip()
                if tok.startswith("H") and len(tok) >= 4:
                    h_codes.add(tok[:4])

            # Flash point < 0°C (H224)
            if h_codes & flash_lt_0_h:
                summary["flash_lt_0"]["volume_l"] += volume_l
                summary["flash_lt_0"]["count"] += 1

            # Flash point < 55°C (H224, H225, H226)
            if h_codes & flash_lt_55_h:
                summary["flash_lt_55"]["volume_l"] += volume_l
                summary["flash_lt_55"]["count"] += 1

            # Very toxic: GHS06 + (H300, H310, H330)
            if "GHS06" in pictos and (h_codes & very_toxic_h):
                summary["very_toxic"]["mass_kg"] += mass_kg
                summary["very_toxic"]["count"] += 1
            # Toxic: GHS06 + (H301, H311, H331) but not very toxic
            elif "GHS06" in pictos and (h_codes & toxic_h):
                summary["toxic"]["mass_kg"] += mass_kg
                summary["toxic"]["count"] += 1

            # Oxidizer: GHS03
            if "GHS03" in pictos:
                summary["oxidizer"]["mass_kg"] += mass_kg
                summary["oxidizer"]["count"] += 1

            # Environmental hazard: GHS09
            if "GHS09" in pictos:
                summary["env_hazard"]["mass_kg"] += mass_kg
                summary["env_hazard"]["count"] += 1

            # Corrosive/Irritant/Harmful: GHS05 or GHS07
            if "GHS05" in pictos or "GHS07" in pictos:
                summary["corrosive_irritant"]["mass_kg"] += mass_kg
                summary["corrosive_irritant"]["count"] += 1

        return self.write_json({"summary": summary})

    def handle_icpe_summary_by_place(self):
        """Calculate ICPE summary totals by hazard category AND place group."""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                'SELECT place, pictograms, hazard_statements, "mass (g)", "volume (l)" FROM inventory WHERE deleted_at IS NULL'
            ).fetchall()

        place_groups = ["smpc_galvano", "solgel", "chips"]

        def get_place_group(place_raw):
            if not place_raw:
                return None
            place = place_raw.lower().strip()
            if place.startswith("smpc") or place == "galvano":
                return "smpc_galvano"
            if place.startswith("solgel"):
                return "solgel"
            if place.startswith("chips"):
                return "chips"
            return None

        # Initialize structure
        summary = {
            "flash_lt_0": {pg: {"volume_l": 0.0, "count": 0} for pg in place_groups},
            "flash_lt_55": {pg: {"volume_l": 0.0, "count": 0} for pg in place_groups},
            "very_toxic": {pg: {"mass_kg": 0.0, "count": 0} for pg in place_groups},
            "toxic": {pg: {"mass_kg": 0.0, "count": 0} for pg in place_groups},
            "oxidizer": {pg: {"mass_kg": 0.0, "count": 0} for pg in place_groups},
            "env_hazard": {pg: {"mass_kg": 0.0, "count": 0} for pg in place_groups},
            "corrosive_irritant": {pg: {"mass_kg": 0.0, "count": 0} for pg in place_groups},
        }

        # H-codes for classification
        very_toxic_h = {"H300", "H310", "H330"}
        toxic_h = {"H301", "H311", "H331"}
        flash_lt_0_h = {"H224"}
        flash_lt_55_h = {"H224", "H225", "H226"}

        for row in rows:
            place_group = get_place_group(row["place"])
            if not place_group:
                continue

            pictos_raw = (row["pictograms"] or "").upper()
            h_raw = (row["hazard_statements"] or "").upper()
            mass_g = self._parse_number(row["mass (g)"])
            volume_l = self._parse_number(row["volume (l)"])
            mass_kg = mass_g / 1000.0 if mass_g else 0.0

            # Parse pictograms
            pictos = set()
            for tok in re.split(r"[,;|]", pictos_raw):
                m = re.search(r"GHS0*(\d{1,2})", tok)
                if m:
                    pictos.add(f"GHS{m.group(1).zfill(2)}")

            # Parse H-codes
            h_codes = set()
            for tok in re.split(r"[,;|]", h_raw):
                tok = tok.strip()
                if tok.startswith("H") and len(tok) >= 4:
                    h_codes.add(tok[:4])

            # Flash point < 0°C (H224)
            if h_codes & flash_lt_0_h:
                summary["flash_lt_0"][place_group]["volume_l"] += volume_l
                summary["flash_lt_0"][place_group]["count"] += 1

            # Flash point < 55°C (H224, H225, H226)
            if h_codes & flash_lt_55_h:
                summary["flash_lt_55"][place_group]["volume_l"] += volume_l
                summary["flash_lt_55"][place_group]["count"] += 1

            # Very toxic: GHS06 + (H300, H310, H330)
            if "GHS06" in pictos and (h_codes & very_toxic_h):
                summary["very_toxic"][place_group]["mass_kg"] += mass_kg
                summary["very_toxic"][place_group]["count"] += 1
            # Toxic: GHS06 + (H301, H311, H331) but not very toxic
            elif "GHS06" in pictos and (h_codes & toxic_h):
                summary["toxic"][place_group]["mass_kg"] += mass_kg
                summary["toxic"][place_group]["count"] += 1

            # Oxidizer: GHS03
            if "GHS03" in pictos:
                summary["oxidizer"][place_group]["mass_kg"] += mass_kg
                summary["oxidizer"][place_group]["count"] += 1

            # Environmental hazard: GHS09
            if "GHS09" in pictos:
                summary["env_hazard"][place_group]["mass_kg"] += mass_kg
                summary["env_hazard"][place_group]["count"] += 1

            # Corrosive/Irritant/Harmful: GHS05 or GHS07
            if "GHS05" in pictos or "GHS07" in pictos:
                summary["corrosive_irritant"][place_group]["mass_kg"] += mass_kg
                summary["corrosive_irritant"][place_group]["count"] += 1

        return self.write_json({"summary": summary, "place_groups": place_groups})

    def handle_export(self, query: str):
        """Export product names for LLM presentation.

        Returns plain text with one product per line.
        Format: product_name_complete | chemical_name | CAS
        """
        params = parse_qs(query)
        q = (params.get("q") or [""])[0].strip()
        fmt = (params.get("format") or ["txt"])[0].lower()

        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            columns = load_columns(conn)
            use_fts = has_fts(conn)
            deleted_filter = "deleted_at IS NULL"

            if q:
                match = build_match_query(q)
                if use_fts and match:
                    sql = (
                        "SELECT inventory.product_name_complete, inventory.chemical_name, "
                        "inventory.cas_numbers, inventory.iupac_name "
                        "FROM inventory_fts "
                        "JOIN inventory ON inventory_fts.rowid = inventory.rowid "
                        f"WHERE inventory_fts MATCH ? AND inventory.{deleted_filter} "
                        "ORDER BY inventory.product_name_complete COLLATE NOCASE"
                    )
                    rows = conn.execute(sql, (match,)).fetchall()
                else:
                    like = f"%{q}%"
                    where = " OR ".join([f"\"{c}\" LIKE ?" for c in columns])
                    sql = (
                        "SELECT product_name_complete, chemical_name, cas_numbers, iupac_name "
                        f"FROM inventory WHERE ({where}) AND {deleted_filter} "
                        "ORDER BY product_name_complete COLLATE NOCASE"
                    )
                    rows = conn.execute(sql, [like] * len(columns)).fetchall()
            else:
                sql = (
                    "SELECT product_name_complete, chemical_name, cas_numbers, iupac_name "
                    f"FROM inventory WHERE {deleted_filter} "
                    "ORDER BY product_name_complete COLLATE NOCASE"
                )
                rows = conn.execute(sql).fetchall()

        # Build output
        lines = []
        for row in rows:
            product = row["product_name_complete"] or ""
            chemical = row["chemical_name"] or ""
            cas = row["cas_numbers"] or ""
            iupac = row["iupac_name"] or ""

            # Use best available name
            name = product or chemical or iupac or cas
            if not name.strip():
                continue

            if fmt == "json":
                lines.append({
                    "name": name,
                    "product_name": product,
                    "chemical_name": chemical,
                    "cas": cas,
                    "iupac": iupac,
                })
            else:
                # txt format: clean, one name per line
                lines.append(name.strip())

        if fmt == "json":
            # Return JSON for structured LLM input
            raw = json.dumps({"products": lines, "count": len(lines)}, ensure_ascii=False, indent=2).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="export_produits.json"')
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        else:
            # Plain text, one name per line (ideal for LLM prompt)
            content = "\n".join(lines)
            raw = content.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="export_produits.txt"')
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    def _parse_number(self, val: str | None) -> float:
        """Parse a number from a string, handling various formats."""
        if not val:
            return 0.0
        try:
            cleaned = re.sub(r"[^\d.,\-]", "", str(val))
            cleaned = cleaned.replace(",", ".")
            return float(cleaned) if cleaned else 0.0
        except (ValueError, TypeError):
            return 0.0

    def handle_metrics_summary(self):
        """Return metrics summary."""
        return self.write_json(get_summary())

    def handle_metrics_daily(self, query: str):
        """Return daily metrics."""
        params = parse_qs(query)
        start = (params.get("start") or [None])[0]
        end = (params.get("end") or [None])[0]
        totals = get_daily_totals(start, end)
        details = get_daily_stats(start, end)
        return self.write_json({"totals": totals, "details": details})

    def handle_metrics_top_searches(self, query: str):
        """Return top search queries."""
        params = parse_qs(query)
        limit = int((params.get("limit") or ["20"])[0])
        start = (params.get("start") or [None])[0]
        return self.write_json({"searches": get_top_searches(limit, start)})

    def handle_metrics_top_sds(self, query: str):
        """Return top accessed SDS."""
        params = parse_qs(query)
        limit = int((params.get("limit") or ["20"])[0])
        start = (params.get("start") or [None])[0]
        return self.write_json({"sds": get_top_sds(limit, start)})

    def handle_search(self, query: str):
        params = parse_qs(query)
        q = (params.get("q") or [""])[0].strip()

        # Log search query for metrics
        if q:
            log_search(q)
        sort = (params.get("sort") or [""])[0].strip()
        direction = (params.get("dir") or ["asc"])[0].lower()
        limit = int((params.get("limit") or ["200"])[0])
        offset = int((params.get("offset") or ["0"])[0])

        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            columns = load_columns(conn)
            use_fts = has_fts(conn)

            order_dir = "DESC" if direction == "desc" else "ASC"
            order_sql = ""
            if sort and sort in columns:
                order_sql = f" ORDER BY \"{sort}\" COLLATE NOCASE {order_dir}"

            rows = []
            total = 0

            # Base filter: exclude soft-deleted rows
            deleted_filter = "deleted_at IS NULL"

            if q:
                match = build_match_query(q)
                if use_fts and match:
                    base_sql = (
                        " FROM inventory_fts "
                        " JOIN inventory ON inventory_fts.rowid = inventory.rowid "
                        f" WHERE inventory_fts MATCH ? AND inventory.{deleted_filter}"
                    )
                    total = conn.execute(
                        f"SELECT COUNT(1){base_sql}", (match,)
                    ).fetchone()[0]
                    sql = (
                        "SELECT inventory.rowid, inventory.*" + base_sql
                    )
                    if order_sql:
                        sql += order_sql
                    else:
                        sql += " ORDER BY bm25(inventory_fts)"
                    sql += " LIMIT ? OFFSET ?"
                    rows = conn.execute(sql, (match, limit, offset)).fetchall()
                else:
                    # Fallback: LIKE on all text columns
                    like = f"%{q}%"
                    where = " OR ".join([f"\"{c}\" LIKE ?" for c in columns])
                    total = conn.execute(
                        f"SELECT COUNT(1) FROM inventory WHERE ({where}) AND {deleted_filter}",
                        [like] * len(columns),
                    ).fetchone()[0]
                    sql = (
                        f"SELECT rowid, * FROM inventory WHERE ({where}) AND {deleted_filter}" + order_sql
                    )
                    sql += " LIMIT ? OFFSET ?"
                    rows = conn.execute(
                        sql, [like] * len(columns) + [limit, offset]
                    ).fetchall()
            else:
                total = conn.execute(f"SELECT COUNT(1) FROM inventory WHERE {deleted_filter}").fetchone()[0]
                sql = f"SELECT rowid, * FROM inventory WHERE {deleted_filter}"
                if order_sql:
                    sql += order_sql
                sql += " LIMIT ? OFFSET ?"
                rows = conn.execute(sql, (limit, offset)).fetchall()

            data = [dict(row) for row in rows]
            for item in data:
                sds_path = item.get("sds_path") or ""
                if sds_path:
                    if re.match(r"^[A-Za-z]:\\\\", sds_path) or Path(sds_path).is_absolute():
                        rel = Path(sds_path).name
                    else:
                        rel = sds_path.replace("\\\\", "/").lstrip("/")
                    item["sds_url"] = f"/sds/{rel}"
                else:
                    item["sds_url"] = ""

            # Global counts (entire database, excluding deleted)
            total_all = conn.execute(f"SELECT COUNT(1) FROM inventory WHERE {deleted_filter}").fetchone()[0]
            with_cas = conn.execute(
                f"SELECT COUNT(1) FROM inventory WHERE {deleted_filter} AND cas_numbers IS NOT NULL AND cas_numbers != ''"
            ).fetchone()[0]
            with_risks = conn.execute(
                f"SELECT COUNT(1) FROM inventory WHERE {deleted_filter} AND "
                "((pictograms IS NOT NULL AND pictograms != '') OR "
                "(hazard_statements IS NOT NULL AND hazard_statements != ''))"
            ).fetchone()[0]
            with_sds = conn.execute(
                f"SELECT COUNT(1) FROM inventory WHERE {deleted_filter} AND sds_path IS NOT NULL AND sds_path != ''"
            ).fetchone()[0]

        return self.write_json({
            "total": total,
            "returned": len(data),
            "total_all": total_all,
            "with_cas": with_cas,
            "with_risks": with_risks,
            "with_sds": with_sds,
            "rows": data,
        })

    def handle_sds(self, path: str):
        rel = path[len("/sds/") :]
        if not rel:
            self.send_error(HTTPStatus.NOT_FOUND)
            return

        # Extract CAS number from filename (e.g., "7732-18-5-SDS.pdf" -> "7732-18-5")
        filename = Path(rel).stem
        if filename.endswith("-SDS"):
            cas_number = filename[:-4]
            log_sds_access(cas_number)
        try:
            target = safe_path(self.sds_root, rel)
        except ValueError:
            self.send_error(HTTPStatus.BAD_REQUEST)
            return
        if not target.exists():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        # Serve file directly to avoid SimpleHTTPRequestHandler path translation
        ctype, _ = mimetypes.guess_type(str(target))
        if not ctype:
            ctype = "application/octet-stream"
        try:
            data = target.read_bytes()
        except OSError:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def write_json(self, payload: dict):
        raw = json.dumps(payload, ensure_ascii=True).encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def main() -> int:
    global EDIT_PASSWORD, BACKUP_DIR, BACKUP_KEEP

    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default="inventory.sqlite")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--sds-root",
        default=str(Path(__file__).parent),  # server_display/
    )
    parser.add_argument(
        "--metrics-db",
        default=str(Path(__file__).parent / "metrics.sqlite"),
        help="Path to metrics database",
    )
    parser.add_argument(
        "--edit-password",
        default=os.environ.get("EDIT_PASSWORD", ""),
        help="Password for edit operations (empty = editing disabled)",
    )
    parser.add_argument(
        "--backup-dir",
        default=os.environ.get("BACKUP_DIR", str(Path(__file__).parent / "backups")),
        help="Directory for daily backups",
    )
    parser.add_argument(
        "--backup-keep",
        type=int,
        default=int(os.environ.get("BACKUP_KEEP", "7")),
        help="Number of daily backups to keep",
    )
    args = parser.parse_args()

    # Set global edit config
    EDIT_PASSWORD = args.edit_password
    BACKUP_DIR = Path(args.backup_dir) if args.edit_password else None
    BACKUP_KEEP = args.backup_keep

    db_path = Path(args.db)
    if not db_path.exists():
        raise SystemExit(f"DB not found: {db_path}")

    sds_root = Path(args.sds_root)
    if not sds_root.exists():
        print(f"Warning: sds root not found: {sds_root}")

    # Initialize metrics database
    metrics_path = Path(args.metrics_db)
    init_metrics_db(metrics_path)
    print(f"Metrics DB: {metrics_path}")

    server = ThreadingHTTPServer(
        (args.host, args.port),
        lambda *a, **kw: InventoryHandler(*a, db_path=db_path, sds_root=sds_root, **kw),
    )

    print(f"Serving on http://{args.host}:{args.port}")
    print(f"DB: {db_path}")
    print(f"SDS root: {sds_root}")
    if EDIT_PASSWORD:
        print(f"Edit mode: ENABLED (backup dir: {BACKUP_DIR})")
    else:
        print("Edit mode: DISABLED (use --edit-password to enable)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
