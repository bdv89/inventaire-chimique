"""Search and columns API endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from app.dependencies import get_db, get_client_ip, check_read_auth
from app.main import limiter
from app.utils import build_match_query, load_columns_async, has_fts

router = APIRouter()

# Filtres par colonne (f_<colonne>=texte) : certaines colonnes affichees agregent plusieurs
# champs de la base (ex. « Produit / Chimie » montre aussi le nom chimique et le code
# produit). Le filtre doit porter sur ce que l'utilisateur voit dans la cellule.
FILTER_TARGETS = {
    "product_name_complete": [
        "product_name_complete", "chemical_name", "molecular_formula",
        "purity_grade", "code_produit",
    ],
    "mass_volume": ["mass (g)", "volume (l)"],
    "hazard_statements_text": ["hazard_statements", "hazard_statements_text"],
    "precautionary_statements_text": ["precautionary_statements", "precautionary_statements_text"],
}


def build_column_filters(query_params, columns: list[str]) -> tuple[str, list[str]]:
    """Return (" AND (...)" SQL, params) for the f_* query params, AND-combined.

    Les noms de colonnes ne sont jamais pris tels quels dans l'URL : seuls ceux presents
    dans `columns` (colonnes reelles de la table) entrent dans le SQL.
    """
    sql = ""
    params: list[str] = []
    for key, value in query_params.items():
        if not key.startswith("f_") or not value.strip():
            continue
        col = key[2:]
        targets = [c for c in FILTER_TARGETS.get(col, [col]) if c in columns]
        if not targets:
            continue
        sql += " AND (" + " OR ".join(f'inventory."{c}" LIKE ?' for c in targets) + ")"
        params += [f"%{value.strip()}%"] * len(targets)
    return sql, params


@router.get("/search")
@limiter.limit("60/minute")
async def search(
    request: Request,
    q: str = Query(""),
    sort: str = Query(""),
    dir: str = Query("asc"),
    limit: int = Query(200),
    offset: int = Query(0),
    loc: str = Query(""),
    db=Depends(get_db),
    client_ip: str | None = Depends(get_client_ip),
    _auth: bool = Depends(check_read_auth),
):
    """Search inventory with FTS5 or LIKE fallback."""
    from app.routes.metrics import log_request_async, log_search_async

    await log_request_async("/api/search", client_ip)

    columns = await load_columns_async(db)
    use_fts = await has_fts(db)

    order_dir = "DESC" if dir.lower() == "desc" else "ASC"
    order_sql = ""
    if sort and sort in columns:
        order_sql = f' ORDER BY "{sort}" COLLATE NOCASE {order_dir}'

    deleted_filter = "deleted_at IS NULL"
    filter_sql, filter_params = build_column_filters(request.query_params, columns)
    # `loc` = emplacement normalise (QR d'armoire) : egalite stricte sur l'id, pas un
    # LIKE, sinon 'armoire-1' ramenerait aussi 'armoire-1x'.
    if loc.strip() and "location_id" in columns:
        filter_sql += " AND inventory.location_id = ?"
        filter_params.append(loc.strip())

    if q.strip():
        # Log search query
        await log_search_async(q.strip())

        match = build_match_query(q.strip())
        if use_fts and match:
            base_sql = (
                " FROM inventory_fts "
                " JOIN inventory ON inventory_fts.rowid = inventory.rowid "
                f" WHERE inventory_fts MATCH ? AND inventory.{deleted_filter}"
                + filter_sql
            )
            async with db.execute(f"SELECT COUNT(1){base_sql}", [match] + filter_params) as cursor:
                total = (await cursor.fetchone())[0]

            sql = "SELECT inventory.rowid, inventory.*" + base_sql
            if order_sql:
                sql += order_sql
            else:
                sql += " ORDER BY bm25(inventory_fts)"
            sql += " LIMIT ? OFFSET ?"

            async with db.execute(sql, [match] + filter_params + [limit, offset]) as cursor:
                rows = await cursor.fetchall()
        else:
            # Fallback: LIKE on all text columns
            like = f"%{q.strip()}%"
            where = " OR ".join([f'"{c}" LIKE ?' for c in columns])
            where_sql = f"({where}) AND {deleted_filter}{filter_sql}"
            where_params = [like] * len(columns) + filter_params

            async with db.execute(
                f"SELECT COUNT(1) FROM inventory WHERE {where_sql}", where_params
            ) as cursor:
                total = (await cursor.fetchone())[0]

            sql = f"SELECT rowid, * FROM inventory WHERE {where_sql}"
            sql += order_sql if order_sql else ""
            sql += " LIMIT ? OFFSET ?"

            async with db.execute(sql, where_params + [limit, offset]) as cursor:
                rows = await cursor.fetchall()
    else:
        where_sql = f"{deleted_filter}{filter_sql}"
        async with db.execute(
            f"SELECT COUNT(1) FROM inventory WHERE {where_sql}", filter_params
        ) as cursor:
            total = (await cursor.fetchone())[0]

        sql = f"SELECT rowid, * FROM inventory WHERE {where_sql}"
        if order_sql:
            sql += order_sql
        sql += " LIMIT ? OFFSET ?"

        async with db.execute(sql, filter_params + [limit, offset]) as cursor:
            rows = await cursor.fetchall()

    # Convert rows to dicts and add sds_url
    import re
    from pathlib import Path

    data = [dict(row) for row in rows]
    for item in data:
        sds_path = item.get("sds_path") or ""
        if sds_path:
            if re.match(r"^[A-Za-z]:\\\\", sds_path) or Path(sds_path).is_absolute():
                rel = Path(sds_path).name
            else:
                rel = sds_path.replace("\\\\", "/").lstrip("/")
            item["sds_url"] = f"sds/{rel}"
        else:
            item["sds_url"] = ""

    # Global counts
    async with db.execute(f"SELECT COUNT(1) FROM inventory WHERE {deleted_filter}") as cursor:
        total_all = (await cursor.fetchone())[0]

    async with db.execute(
        f"SELECT COUNT(1) FROM inventory WHERE {deleted_filter} AND cas_numbers IS NOT NULL AND cas_numbers != ''"
    ) as cursor:
        with_cas = (await cursor.fetchone())[0]

    async with db.execute(
        f"SELECT COUNT(1) FROM inventory WHERE {deleted_filter} AND "
        "((pictograms IS NOT NULL AND pictograms != '') OR "
        "(hazard_statements IS NOT NULL AND hazard_statements != ''))"
    ) as cursor:
        with_risks = (await cursor.fetchone())[0]

    async with db.execute(
        f"SELECT COUNT(1) FROM inventory WHERE {deleted_filter} AND sds_path IS NOT NULL AND sds_path != ''"
    ) as cursor:
        with_sds = (await cursor.fetchone())[0]

    return {
        "total": total,
        "returned": len(data),
        "total_all": total_all,
        "with_cas": with_cas,
        "with_risks": with_risks,
        "with_sds": with_sds,
        "rows": data,
    }


@router.get("/columns")
@limiter.limit("60/minute")
async def get_columns(
    request: Request,
    db=Depends(get_db),
    client_ip: str | None = Depends(get_client_ip),
    _auth: bool = Depends(check_read_auth),
):
    """Get list of inventory columns."""
    from app.routes.metrics import log_request_async

    await log_request_async("/api/columns", client_ip)
    columns = await load_columns_async(db)
    return {"columns": columns}
