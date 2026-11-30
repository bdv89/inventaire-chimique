"""ICPE summary API endpoints."""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends

from app.dependencies import get_db, get_client_ip
from app.utils import parse_number

router = APIRouter()


def parse_pictograms(pictos_raw: str) -> set[str]:
    """Parse pictogram codes from raw string."""
    pictos = set()
    for tok in re.split(r"[,;|]", pictos_raw.upper()):
        m = re.search(r"GHS0*(\d{1,2})", tok)
        if m:
            pictos.add(f"GHS{m.group(1).zfill(2)}")
    return pictos


def parse_h_codes(h_raw: str) -> set[str]:
    """Parse H-codes from raw string."""
    h_codes = set()
    for tok in re.split(r"[,;|]", h_raw.upper()):
        tok = tok.strip()
        if tok.startswith("H") and len(tok) >= 4:
            h_codes.add(tok[:4])
    return h_codes


@router.get("/icpe-summary")
async def icpe_summary(
    db=Depends(get_db),
    client_ip: str | None = Depends(get_client_ip),
):
    """Calculate ICPE summary totals by hazard category."""
    from app.routes.metrics import log_request_async

    await log_request_async("/api/icpe-summary", client_ip)

    async with db.execute(
        'SELECT pictograms, hazard_statements, "mass (g)", "volume (l)" FROM inventory WHERE deleted_at IS NULL'
    ) as cursor:
        rows = await cursor.fetchall()

    # Initialize counters
    summary = {
        "flash_lt_0": {"volume_l": 0.0, "count": 0, "label": "Point eclair < 0C (H224)"},
        "flash_lt_55": {"volume_l": 0.0, "count": 0, "label": "Point eclair < 55C (H224/H225/H226)"},
        "very_toxic": {"mass_kg": 0.0, "count": 0, "label": "Tres toxique (GHS06 + H300/H310/H330)"},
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
        pictos = parse_pictograms(row["pictograms"] or "")
        h_codes = parse_h_codes(row["hazard_statements"] or "")
        mass_g = parse_number(row["mass (g)"])
        volume_l = parse_number(row["volume (l)"])
        mass_kg = mass_g / 1000.0 if mass_g else 0.0

        # Flash point < 0C (H224)
        if h_codes & flash_lt_0_h:
            summary["flash_lt_0"]["volume_l"] += volume_l
            summary["flash_lt_0"]["count"] += 1

        # Flash point < 55C (H224, H225, H226)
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

    return {"summary": summary}


@router.get("/icpe-summary-by-place")
async def icpe_summary_by_place(
    db=Depends(get_db),
    client_ip: str | None = Depends(get_client_ip),
):
    """Calculate ICPE summary totals by hazard category AND place group."""
    from app.routes.metrics import log_request_async

    await log_request_async("/api/icpe-summary-by-place", client_ip)

    async with db.execute(
        'SELECT place, pictograms, hazard_statements, "mass (g)", "volume (l)" FROM inventory WHERE deleted_at IS NULL'
    ) as cursor:
        rows = await cursor.fetchall()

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

        pictos = parse_pictograms(row["pictograms"] or "")
        h_codes = parse_h_codes(row["hazard_statements"] or "")
        mass_g = parse_number(row["mass (g)"])
        volume_l = parse_number(row["volume (l)"])
        mass_kg = mass_g / 1000.0 if mass_g else 0.0

        # Flash point < 0C (H224)
        if h_codes & flash_lt_0_h:
            summary["flash_lt_0"][place_group]["volume_l"] += volume_l
            summary["flash_lt_0"][place_group]["count"] += 1

        # Flash point < 55C (H224, H225, H226)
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

    return {"summary": summary, "place_groups": place_groups}
