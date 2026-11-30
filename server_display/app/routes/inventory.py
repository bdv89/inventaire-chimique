"""Inventory CRUD API endpoints."""
from __future__ import annotations

import json
import re
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request

from app.config import get_settings
from app.dependencies import get_db, get_client_ip
from app.main import limiter
from app.utils import CAS_RE, load_columns_async, validate_cas_checksum

router = APIRouter()

# Plafond de la creation en lot (`_count`). L'ecriture etant ouverte sans
# authentification, un `_count` non borne transformerait un POST anonyme en
# creation massive : ce plafond est le garde-fou, pas un confort d'ergonomie.
# L'attribut `max` de l'input HTML ne protege de rien, la validation est ici.
MAX_CREATE_COUNT = 20

# FDS nommee par CAS (SDS/<cas>-SDS.pdf), par opposition a une FDS nommee
# d'apres le produit, liee a la main via l'upload et qu'on ne touche pas.
CAS_SDS_RE = re.compile(r"^SDS/(\d{2,7}-\d{2}-\d)-SDS\.pdf$")


def _sds_for_cas(cas_value: str | None, current_sds: str | None) -> str | None:
    """sds_path a ecrire apres une saisie de CAS, ou None si rien a changer.

    Le lien FDS affiche vient de `sds_path`, jamais de `cas_numbers` : sans ce
    recalcul, un CAS corrige a la main garderait la FDS de l'ancien CAS.
    """
    cas = next(
        (c for c in CAS_RE.findall(cas_value or "") if validate_cas_checksum(c)),
        "",
    )
    if cas and (get_settings().sds_root / "SDS" / f"{cas}-SDS.pdf").exists():
        return f"SDS/{cas}-SDS.pdf"
    match = CAS_SDS_RE.match((current_sds or "").replace("\\", "/"))
    if match and match.group(1) != cas:
        return ""
    return None


async def _log_edit(db, rowid: int, action: str, changes: dict, client_ip: str | None) -> None:
    """Log an edit action to the edit_log table."""
    await db.execute(
        "INSERT INTO edit_log (inventory_rowid, action, field_changes, user_ip) VALUES (?, ?, ?, ?)",
        (rowid, action, json.dumps(changes, ensure_ascii=False), client_ip),
    )


async def _sync_fts_row(db, rowid: int) -> None:
    """Sync a single row to the FTS index."""
    # Get FTS columns
    async with db.execute("PRAGMA table_info(inventory_fts)") as cursor:
        fts_info = await cursor.fetchall()
    fts_cols = [row[1] for row in fts_info if row[1] != "rowid"]

    # Delete old FTS entry
    await db.execute("DELETE FROM inventory_fts WHERE rowid = ?", (rowid,))

    # Re-insert from inventory (if not deleted)
    col_list = ", ".join(f'"{c}"' for c in fts_cols)
    async with db.execute(
        f"SELECT rowid, {col_list} FROM inventory WHERE rowid = ? AND deleted_at IS NULL",
        (rowid,),
    ) as cursor:
        row = await cursor.fetchone()

    if row:
        placeholders = ", ".join(["?"] * (len(fts_cols) + 1))
        await db.execute(
            f"INSERT INTO inventory_fts (rowid, {', '.join(f'\"' + c + '\"' for c in fts_cols)}) VALUES ({placeholders})",
            tuple(row),
        )


@router.get("/edit-enabled")
async def edit_enabled():
    """Editing is open (no password required); always enabled."""
    return {"enabled": True}


@router.get("/inventory/{rowid}")
async def get_inventory_row(
    rowid: int,
    db=Depends(get_db),
):
    """Get a single inventory row by rowid."""
    async with db.execute(
        "SELECT rowid, * FROM inventory WHERE rowid = ? AND deleted_at IS NULL",
        (rowid,),
    ) as cursor:
        row = await cursor.fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="Row not found")

    return {"row": dict(row)}


@router.post("/inventory")
@limiter.limit("10/minute")
async def create_inventory(
    request: Request,
    db=Depends(get_db),
    client_ip: str | None = Depends(get_client_ip),
):
    """Create one or `_count` identical inventory rows (no auth; rate-limited)."""
    try:
        data = await request.json()
    except Exception:
        return {"success": False, "error": "Invalid JSON"}

    # `_count` est une cle meta, comme `_version` dans update_inventory : extraite
    # avant le calcul de insert_cols, elle n'est donc jamais ecrite en base.
    # Un flacon = une ligne (regle du recomptage galvano) : N exemplaires donnent
    # N lignes distinctes, chacune modifiable et supprimable seule.
    count = data.pop("_count", 1)

    if data.get("cas_numbers") and not data.get("sds_path"):
        sds = _sds_for_cas(data["cas_numbers"], None)
        if sds:
            data["sds_path"] = sds
    try:
        count = int(count)
    except (TypeError, ValueError):
        return {"success": False, "error": "Nombre d'exemplaires invalide"}
    if not 1 <= count <= MAX_CREATE_COUNT:
        return {
            "success": False,
            "error": f"Nombre d'exemplaires hors limites (1-{MAX_CREATE_COUNT})",
        }

    columns = await load_columns_async(db)
    editable_cols = [c for c in columns if c not in ("version", "deleted_at")]
    insert_cols = [c for c in data.keys() if c in editable_cols]

    if not insert_cols:
        return {"success": False, "error": "No valid fields"}

    col_list = ", ".join(f'"{c}"' for c in insert_cols)
    placeholders = ", ".join(["?"] * len(insert_cols))
    values = [data.get(c, "") for c in insert_cols]

    # Un lot doit rester lisible dans l'audit, et non paraitre comme N creations
    # independantes faites au meme instant.
    audit_payload = {**data, "_count": count} if count > 1 else data

    # Boucle serveur, un seul commit : la repetition ne coute qu'une unite du
    # rate-limit (10/min) et reste atomique. Boucler cote navigateur laisserait
    # une creation partielle derriere un 429.
    rowids = []
    for _ in range(count):
        cursor = await db.execute(
            f"INSERT INTO inventory ({col_list}, version) VALUES ({placeholders}, 1)",
            values,
        )
        rowids.append(cursor.lastrowid)

        # Log the creation
        await _log_edit(db, cursor.lastrowid, "create", audit_payload, client_ip)

        # Sync FTS
        await _sync_fts_row(db, cursor.lastrowid)

    await db.commit()

    # `rowid` est conserve : edit.js et les tests existants en dependent.
    return {"success": True, "rowid": rowids[0], "rowids": rowids, "created": len(rowids)}


@router.put("/inventory/{rowid}")
@limiter.limit("10/minute")
async def update_inventory(
    rowid: int,
    request: Request,
    db=Depends(get_db),
    client_ip: str | None = Depends(get_client_ip),
):
    """Update an inventory row (no auth; rate-limited)."""
    try:
        data = await request.json()
    except Exception:
        return {"success": False, "error": "Invalid JSON"}

    expected_version = data.pop("_version", None)

    # Check row exists and version matches
    async with db.execute(
        "SELECT rowid, * FROM inventory WHERE rowid = ? AND deleted_at IS NULL",
        (rowid,),
    ) as cursor:
        current = await cursor.fetchone()

    if not current:
        return {"success": False, "error": "Row not found"}

    current_dict = dict(current)
    current_version = current_dict.get("version") or 1

    if expected_version is not None and current_version != expected_version:
        return {
            "success": False,
            "error": "Version conflict - row was modified",
            "current_version": current_version,
        }

    # Filter to valid editable columns
    columns = await load_columns_async(db)
    editable_cols = [c for c in columns if c not in ("version", "deleted_at")]
    update_cols = [c for c in data.keys() if c in editable_cols]

    if not update_cols:
        return {"success": False, "error": "No valid fields to update"}

    # Build changes dict (old -> new)
    changes = {}
    for col in update_cols:
        old_val = current_dict.get(col)
        new_val = data[col]
        if old_val != new_val:
            changes[col] = [old_val, new_val]

    if "cas_numbers" in changes and "sds_path" not in data:
        old_sds = current_dict.get("sds_path")
        new_sds = _sds_for_cas(data["cas_numbers"], old_sds)
        # La base stocke souvent `SDS\<cas>-SDS.pdf` : meme fichier, pas un changement.
        if new_sds is not None and new_sds != (old_sds or "").replace("\\", "/"):
            data["sds_path"] = new_sds
            changes["sds_path"] = [old_sds, new_sds]

    if not changes:
        return {"success": True, "message": "No changes", "rowid": rowid}

    # Build UPDATE statement
    set_clause = ", ".join(f'"{c}" = ?' for c in changes.keys())
    values = [data[c] for c in changes.keys()]
    values.append(rowid)

    await db.execute(
        f"UPDATE inventory SET {set_clause}, version = version + 1 WHERE rowid = ?",
        values,
    )

    # Log the update
    await _log_edit(db, rowid, "update", changes, client_ip)

    # Sync FTS
    await _sync_fts_row(db, rowid)

    await db.commit()

    return {
        "success": True,
        "rowid": rowid,
        "updated_fields": list(changes.keys()),
        "new_version": current_version + 1,
    }


@router.delete("/inventory/{rowid}")
@limiter.limit("10/minute")
async def delete_inventory(
    rowid: int,
    request: Request,
    db=Depends(get_db),
    client_ip: str | None = Depends(get_client_ip),
):
    """Soft delete an inventory row (no auth; rate-limited)."""
    # Check row exists
    async with db.execute(
        "SELECT rowid FROM inventory WHERE rowid = ? AND deleted_at IS NULL",
        (rowid,),
    ) as cursor:
        current = await cursor.fetchone()

    if not current:
        return {"success": False, "error": "Row not found"}

    # Soft delete
    now = datetime.now().isoformat()
    await db.execute(
        "UPDATE inventory SET deleted_at = ? WHERE rowid = ?",
        (now, rowid),
    )

    # Log the deletion
    await _log_edit(db, rowid, "delete", {"deleted_at": now}, client_ip)

    # Remove from FTS
    await db.execute("DELETE FROM inventory_fts WHERE rowid = ?", (rowid,))

    await db.commit()

    return {"success": True, "rowid": rowid}
