"""Stock totals API: how much of each product is held, all bottles folded in.

The inventory page answers "where is this bottle". This one answers "how much do
I own", which no page did: it meant searching a product, reading its N rows and
adding the masses by hand.

Three properties of the data shape everything here:

- `mass (g)` and `volume (l)` are **mutually exclusive** per row (not one row in
  2891 carries both) and no density is stored, so the two are summed into two
  separate figures and *never* added together. A product bought both as a powder
  and as a solution legitimately reports both.
- They are TEXT columns holding a handful of typos ('100g', '2 000', '0,5',
  'O.25'). Aggregation runs in Python through `parse_number()` rather than in
  SQL: `CAST('0,5' AS REAL)` is 0.0 and `CAST('2 000' AS REAL)` is 2.0. Same
  full-table-scan-then-fold shape as `icpe.py`; 2568 rows do not need more.
- `place` is free text, 112 spellings for ~30 real cupboards, hierarchy encoded
  with '/'. Only the first segment is trustworthy.
"""
from __future__ import annotations

import re
from collections import Counter

from fastapi import APIRouter, Depends, Request

from app.dependencies import check_read_auth, get_client_ip, get_db
from app.main import limiter
from app.utils import parse_number

router = APIRouter()

# A CAS is three digit groups whose middle one is exactly two digits. That single
# constraint rejects the EC numbers ('203-473-3'), supplier references
# ('1.12516.0025') and placeholders ('-', '/', '77') sharing the column - any of
# which, used as a grouping key, would fuse unrelated products into one total.
_CAS_RE = re.compile(r"^\d{2,7}-\d{2}-\d$")

PLACE_GROUPS = ("smpc", "galvano", "solgel", "chips", "autre")

# Six rows carry neither a name nor a usable CAS. They are gathered rather than
# dropped, so the totals still add up to the live row count.
NO_NAME = "(sans nom ni CAS)"


def normalise_cas(raw: str | None) -> str | None:
    """Return the row's CAS if it really is one, else None.

    Three rows hold two CAS separated by ', '; the first identifies the product.
    """
    if not raw:
        return None
    candidate = raw.split(",")[0].strip()
    return candidate if _CAS_RE.match(candidate) else None


def place_group(raw: str | None) -> str:
    """Map a free-text place onto one of the four sites, or 'autre'.

    Unlike `icpe.py`, an unrecognised place is never skipped: a stock total that
    silently loses rows is worse than one with an 'autre' column.
    """
    if not raw:
        return "autre"
    head = re.sub(r"[^a-z0-9]", "", raw.split("/")[0].lower())
    return head if head in PLACE_GROUPS else "autre"


def group_key(cas_raw: str | None, name_raw: str | None) -> tuple[str, str | None]:
    """Identify the product a row belongs to: its CAS, or failing that its name.

    29% of live rows carry no CAS. Keying on the CAS alone would drop them from
    the page entirely; falling back to the name keeps them countable.
    """
    cas = normalise_cas(cas_raw)
    if cas:
        return f"cas:{cas}", cas
    name = " ".join((name_raw or "").split()).lower()
    return (f"name:{name}", None) if name else (f"name:{NO_NAME}", None)


def _display_name(names: Counter) -> tuple[str, list[str]]:
    """Pick the group's label: the most frequent name, alphabetical on a tie."""
    best = min(names.items(), key=lambda item: (-item[1], item[0]))[0]
    others = sorted(n for n in names if n.casefold() != best.casefold())
    return best, others


@router.get("/stock")
@limiter.limit("60/minute")
async def stock(
    request: Request,
    db=Depends(get_db),
    client_ip: str | None = Depends(get_client_ip),
    _auth: bool = Depends(check_read_auth),
):
    """Return one aggregate per product, with its per-site breakdown."""
    from app.routes.metrics import log_request_async

    await log_request_async("/api/stock", client_ip)

    async with db.execute(
        'SELECT cas_numbers, product_name_complete, place, "mass (g)", "volume (l)" '
        "FROM inventory WHERE deleted_at IS NULL"
    ) as cursor:
        rows = await cursor.fetchall()

    acc: dict[str, dict] = {}

    for row in rows:
        key, cas = group_key(row["cas_numbers"], row["product_name_complete"])
        group = acc.get(key)
        if group is None:
            group = acc[key] = {
                "key": key,
                "cas": cas,
                "names": Counter(),
                "rows": 0,
                "mass_g": 0.0,
                "volume_l": 0.0,
                "no_qty_rows": 0,
                "places": {},
            }

        mass_g = parse_number(row["mass (g)"])
        volume_l = parse_number(row["volume (l)"])

        group["names"][(row["product_name_complete"] or "").strip() or NO_NAME] += 1
        group["rows"] += 1
        group["mass_g"] += mass_g
        group["volume_l"] += volume_l
        if not mass_g and not volume_l:
            group["no_qty_rows"] += 1

        site = group["places"].setdefault(
            place_group(row["place"]), {"rows": 0, "mass_g": 0.0, "volume_l": 0.0}
        )
        site["rows"] += 1
        site["mass_g"] += mass_g
        site["volume_l"] += volume_l

    groups = []
    for group in acc.values():
        name, other_names = _display_name(group.pop("names"))
        # Rounding here, not in the browser: summing floats parsed from text
        # resurrects artefacts like 0.30000000000000004, already present in the
        # stored values themselves.
        group["mass_g"] = round(group["mass_g"], 6)
        group["volume_l"] = round(group["volume_l"], 6)
        for site in group["places"].values():
            site["mass_g"] = round(site["mass_g"], 6)
            site["volume_l"] = round(site["volume_l"], 6)
        groups.append({**group, "name": name, "other_names": other_names})

    groups.sort(key=lambda g: (-g["rows"], g["name"].casefold()))

    # Totals are folded back from the groups rather than counted alongside them,
    # so the header figures and the table can never disagree.
    totals = {
        "groups": len(groups),
        "rows": sum(g["rows"] for g in groups),
        "mass_g": round(sum(g["mass_g"] for g in groups), 6),
        "volume_l": round(sum(g["volume_l"] for g in groups), 6),
        "no_qty_rows": sum(g["no_qty_rows"] for g in groups),
    }

    return {"groups": groups, "place_groups": list(PLACE_GROUPS), "totals": totals}
