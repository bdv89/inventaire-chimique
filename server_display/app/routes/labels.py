"""Impression : emplacements normalises et QR codes (onglet « Impression »).

Les etiquettes elles-memes sont rendues dans le navigateur (static/print.html, CSS
@page) : n'importe quelle imprimante, pas de moteur PDF cote serveur. Ici on ne sert
que ce que le navigateur ne sait pas faire seul : le QR en SVG et la liste des
emplacements (table `locations`, remplie par tools/locations/normalize_places.py).
"""
from __future__ import annotations

import io

import segno
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response

from app.config import get_settings
from app.dependencies import check_read_auth, get_db
from app.main import limiter

router = APIRouter()

# Une URL d'inventaire tient en ~100 caracteres ; la borne evite de faire generer
# au serveur des QR geants a la demande.
MAX_QR_DATA = 500


@router.get("/locations")
@limiter.limit("60/minute")
async def list_locations(
    request: Request,
    db=Depends(get_db),
    _auth: bool = Depends(check_read_auth),
):
    """Emplacements normalises, avec le nombre de flacons actifs de chacun."""
    async with db.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'locations'"
    ) as cursor:
        if not await cursor.fetchone():
            return {"locations": []}

    async with db.execute(
        "SELECT l.id, l.label, COUNT(i.rowid) AS count"
        " FROM locations l"
        " LEFT JOIN inventory i ON i.location_id = l.id AND i.deleted_at IS NULL"
        " GROUP BY l.id ORDER BY l.label COLLATE NOCASE"
    ) as cursor:
        rows = await cursor.fetchall()
    return {"locations": [dict(r) for r in rows]}


@router.get("/print-config")
async def print_config():
    """Base des URLs encodees dans les QR (vide = le navigateur prend sa propre URL)."""
    return {"qr_base_url": get_settings().qr_base_url}


@router.get("/qr.svg")
@limiter.limit("300/minute")
async def qr_svg(
    request: Request,
    data: str = Query(..., min_length=1),
    _auth: bool = Depends(check_read_auth),
):
    """QR code SVG, sans marge ni taille fixe : le CSS de l'etiquette le dimensionne."""
    if len(data) > MAX_QR_DATA:
        raise HTTPException(status_code=400, detail="data trop long")
    # Correction 'm' (15 %) : une etiquette de flacon s'abime, sans grossir le QR
    # au point de le rendre illisible en 15 mm.
    qr = segno.make(data, error="m")
    buf = io.BytesIO()
    qr.save(buf, kind="svg", border=0, xmldecl=False, svgns=True, omitsize=True, dark="#000")
    return Response(
        buf.getvalue(),
        media_type="image/svg+xml",
        headers={"Cache-Control": "public, max-age=86400"},
    )
