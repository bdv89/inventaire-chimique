"""File serving and upload endpoints."""
from __future__ import annotations

import asyncio
import mimetypes
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.config import get_settings
from app.dependencies import get_db, get_client_ip, check_read_auth
from app.utils import CAS_RE, safe_path, validate_cas_checksum, extract_sds_info

router = APIRouter()


@router.get("/sds/{path:path}")
async def serve_sds(
    path: str,
    client_ip: str | None = Depends(get_client_ip),
    _auth: bool = Depends(check_read_auth),
):
    """Serve SDS PDF files."""
    from app.routes.metrics import log_request_async, log_sds_access_async

    await log_request_async("/sds", client_ip)

    settings = get_settings()

    if not path:
        raise HTTPException(status_code=404, detail="File not found")

    # Extract CAS number from filename for metrics
    filename = Path(path).stem
    if filename.endswith("-SDS"):
        cas_number = filename[:-4]
        await log_sds_access_async(cas_number)

    try:
        target = safe_path(settings.sds_root, path)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid path")

    if not target.exists():
        raise HTTPException(status_code=404, detail="File not found")

    ctype, _ = mimetypes.guess_type(str(target))
    if not ctype:
        ctype = "application/octet-stream"

    return FileResponse(
        path=target,
        media_type=ctype,
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )


@router.post("/api/upload")
async def upload_video(
    file: UploadFile = File(...),
    destination: str = "Chemicals_IN",
    client_ip: str | None = Depends(get_client_ip),
):
    """Handle video file upload."""
    from app.routes.metrics import log_request_async

    await log_request_async("/api/upload", client_ip)

    settings = get_settings()

    # Validate destination
    if destination not in ("Chemicals_IN", "Chemicals_OUT"):
        return {"success": False, "error": "Destination invalide"}

    # Validate extension
    if not file.filename:
        return {"success": False, "error": "Nom de fichier manquant"}

    ext = Path(file.filename).suffix.lower()
    if ext not in settings.allowed_video_ext:
        return {"success": False, "error": f"Extension non autorisee: {ext}"}

    # Create destination folder
    dest_folder = Path(__file__).parent.parent.parent / destination
    dest_folder.mkdir(exist_ok=True)

    # Generate filename with timestamp
    timestamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    safe_name = re.sub(r"[^\w\-.]", "_", file.filename)
    final_name = f"{timestamp}_{safe_name}"
    final_path = dest_folder / final_name

    # Save file
    try:
        contents = await file.read()

        # Check size
        if len(contents) > settings.max_upload_size:
            return {
                "success": False,
                "error": f"Fichier trop volumineux (max {settings.max_upload_size // (1024*1024)} MB)",
            }

        with open(final_path, "wb") as f:
            f.write(contents)

        size_mb = round(final_path.stat().st_size / (1024 * 1024), 2)
        print(f"Upload: {final_name} ({size_mb} MB) -> {destination}")

        return {
            "success": True,
            "filename": final_name,
            "destination": destination,
            "size_mb": size_mb,
        }

    except Exception as e:
        print(f"Upload error: {e}")
        return {"success": False, "error": str(e)}


@router.post("/api/upload-sds")
async def upload_sds(
    file: UploadFile = File(...),
    db=Depends(get_db),
    client_ip: str | None = Depends(get_client_ip),
):
    """Handle SDS PDF upload with automatic parsing and inventory linking."""
    from app.routes.metrics import log_request_async

    await log_request_async("/api/upload-sds", client_ip)

    settings = get_settings()

    # Validate file
    if not file.filename:
        return {"success": False, "error": "Nom de fichier manquant"}

    ext = Path(file.filename).suffix.lower()
    if ext != ".pdf":
        return {"success": False, "error": f"Extension non autorisee: {ext} (PDF requis)"}

    try:
        contents = await file.read()

        # Check size
        if len(contents) > settings.max_sds_size:
            return {
                "success": False,
                "error": f"Fichier trop volumineux (max {settings.max_sds_size // (1024*1024)} MB)",
            }

        # Create SDS folder
        sds_folder = settings.sds_root / "SDS"
        sds_folder.mkdir(exist_ok=True)

        # Save to temp file for parsing
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            tmp.write(contents)
            tmp_path = Path(tmp.name)

        # Parse SDS in thread pool (pdfplumber is blocking)
        loop = asyncio.get_event_loop()
        sds_info = await loop.run_in_executor(None, extract_sds_info, tmp_path)

        cas_number = sds_info.get("cas_number")
        product_name = sds_info.get("product_name")

        # Get original filename without extension
        original_name = Path(file.filename).stem
        original_name_clean = re.sub(r'[-_]?SDS$', '', original_name, flags=re.IGNORECASE).strip()

        # If no CAS from parsing, try filename
        if not cas_number:
            match = re.match(r'^([\d-]+)(?:-SDS)?\.pdf$', file.filename, re.IGNORECASE)
            if match and validate_cas_checksum(match.group(1)):
                cas_number = match.group(1)

        # Determine identifier and final filename
        if cas_number:
            identifier = cas_number
            final_name = f"{cas_number}-SDS.pdf"
            search_mode = "cas"
        else:
            safe_name = re.sub(r'[^\w\s\-]', '', original_name_clean)
            safe_name = re.sub(r'\s+', '_', safe_name.strip())
            if not safe_name:
                safe_name = f"SDS_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
            identifier = original_name_clean
            final_name = f"{safe_name}-SDS.pdf"
            search_mode = "name"

        final_path = sds_folder / final_name

        # Backup existing file
        file_existed = final_path.exists()
        if file_existed:
            backup_name = f"{Path(final_name).stem}.backup.{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
            shutil.copy2(final_path, sds_folder / backup_name)

        # Move temp file to final location
        shutil.move(str(tmp_path), str(final_path))

        size_mb = round(final_path.stat().st_size / (1024 * 1024), 2)
        print(f"SDS Upload: {final_name} ({size_mb} MB) - CAS: {cas_number}, Product: {product_name or identifier}")

        # Check if product exists in inventory and update sds_path
        matched_products = []

        if search_mode == "cas":
            async with db.execute(
                "SELECT rowid, cas_numbers, product_name_complete, sds_path FROM inventory WHERE deleted_at IS NULL AND cas_numbers LIKE ?",
                (f"%{cas_number}%",),
            ) as cursor:
                rows = await cursor.fetchall()
            # LIKE est une sous-chaine : sans ce filtre, une FDS 19-77-9 se
            # reliait aussi aux produits 23519-77-9.
            rows = [r for r in rows if cas_number in CAS_RE.findall(r["cas_numbers"] or "")]
        else:
            search_term = f"%{identifier}%"
            async with db.execute(
                "SELECT rowid, cas_numbers, product_name_complete, sds_path FROM inventory WHERE deleted_at IS NULL AND (product_name_complete LIKE ? COLLATE NOCASE OR chemical_name LIKE ? COLLATE NOCASE)",
                (search_term, search_term),
            ) as cursor:
                rows = await cursor.fetchall()

        for row in rows:
            matched_products.append({
                "rowid": row["rowid"],
                "product_name": row["product_name_complete"] or "",
                "cas_numbers": row["cas_numbers"] or "",
                "had_sds": bool(row["sds_path"]),
            })

        # Update sds_path for all matching products
        if matched_products:
            sds_rel_path = f"SDS/{final_name}"
            rowids = [p["rowid"] for p in matched_products]
            placeholders = ",".join("?" * len(rowids))
            await db.execute(
                f"UPDATE inventory SET sds_path = ? WHERE rowid IN ({placeholders})",
                [sds_rel_path] + rowids,
            )
            await db.commit()

        return {
            "success": True,
            "filename": final_name,
            "cas_number": cas_number,
            "product_name": product_name or identifier,
            "search_mode": search_mode,
            "size_mb": size_mb,
            "replaced_existing": file_existed,
            "matched_products": matched_products,
            "products_linked": len(matched_products),
        }

    except Exception as e:
        print(f"SDS Upload error: {e}")
        import traceback
        traceback.print_exc()
        return {"success": False, "error": str(e)}
