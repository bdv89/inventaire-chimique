"""Export API endpoint."""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import PlainTextResponse, JSONResponse

from app.dependencies import get_db, get_client_ip, check_read_auth
from app.main import limiter
from app.utils import build_match_query, load_columns_async, has_fts

router = APIRouter()


@router.get("/export")
@limiter.limit("10/minute")
async def export_products(
    request: Request,
    q: str = Query(""),
    format: str = Query("txt"),
    db=Depends(get_db),
    client_ip: str | None = Depends(get_client_ip),
    _auth: bool = Depends(check_read_auth),
):
    """Export product names for LLM presentation.

    Returns plain text (txt) or JSON, with one product per line/entry.
    """
    from app.routes.metrics import log_request_async

    await log_request_async("/api/export", client_ip)

    columns = await load_columns_async(db)
    use_fts = await has_fts(db)
    deleted_filter = "deleted_at IS NULL"

    if q.strip():
        match = build_match_query(q.strip())
        if use_fts and match:
            sql = (
                "SELECT inventory.product_name_complete, inventory.chemical_name, "
                "inventory.cas_numbers, inventory.iupac_name "
                "FROM inventory_fts "
                "JOIN inventory ON inventory_fts.rowid = inventory.rowid "
                f"WHERE inventory_fts MATCH ? AND inventory.{deleted_filter} "
                "ORDER BY inventory.product_name_complete COLLATE NOCASE"
            )
            async with db.execute(sql, (match,)) as cursor:
                rows = await cursor.fetchall()
        else:
            like = f"%{q.strip()}%"
            where = " OR ".join([f'"{c}" LIKE ?' for c in columns])
            sql = (
                "SELECT product_name_complete, chemical_name, cas_numbers, iupac_name "
                f"FROM inventory WHERE ({where}) AND {deleted_filter} "
                "ORDER BY product_name_complete COLLATE NOCASE"
            )
            async with db.execute(sql, [like] * len(columns)) as cursor:
                rows = await cursor.fetchall()
    else:
        sql = (
            "SELECT product_name_complete, chemical_name, cas_numbers, iupac_name "
            f"FROM inventory WHERE {deleted_filter} "
            "ORDER BY product_name_complete COLLATE NOCASE"
        )
        async with db.execute(sql) as cursor:
            rows = await cursor.fetchall()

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

        if format.lower() == "json":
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

    if format.lower() == "json":
        return JSONResponse(
            content={"products": lines, "count": len(lines)},
            headers={
                "Content-Disposition": 'attachment; filename="export_produits.json"',
            },
        )
    else:
        content = "\n".join(lines)
        return PlainTextResponse(
            content=content,
            headers={
                "Content-Disposition": 'attachment; filename="export_produits.txt"',
            },
        )
