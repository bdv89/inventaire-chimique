"""Product template picker: existing inventory rows offered as models for a new one.

Groups rows by (product name, CAS) and returns one representative row per group.
The unit is the *bottle*, not the substance: the same CAS under two different
names ("Ethanol absolu" / "Ethanol technique") is two templates, because what
gets cloned is a container, not a molecule.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from app.dependencies import get_db, check_read_auth
from app.main import limiter

router = APIRouter()

MAX_LIMIT = 50

# Fields searched, in the three ways a bottle gets identified at the bench.
SEARCH_COLUMNS = ("product_name_complete", "cas_numbers", "code_produit")

# How many safety fields a row carries. A group of 8 rows where only one is
# documented must hand back that one, otherwise cloning loses the data.
_SAFETY_SCORE = " + ".join(
    f"CASE WHEN COALESCE(\"{col}\", '') <> '' THEN 1 ELSE 0 END"
    for col in ("pictograms", "hazard_statements", "precautionary_statements", "sds_path")
)

# SQLite hands the bare columns of a grouped SELECT from the row holding the
# single max() aggregate. Packing the score above the rowid makes that row the
# richest one, most recent on a tie - in one pass, without a second query.
_RANK_KEY = f"MAX(({_SAFETY_SCORE}) * 100000000 + rowid)"


def _escape_like(value: str) -> str:
    """Neutralise LIKE wildcards so a typed '%' stays a literal percent sign."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@router.get("/suggest")
@limiter.limit("60/minute")
async def suggest(
    request: Request,
    q: str = Query(""),
    limit: int = Query(20),
    db=Depends(get_db),
    _auth: bool = Depends(check_read_auth),
):
    """Return reusable templates, most relevant (then most used) first."""
    limit = max(1, min(limit, MAX_LIMIT))
    term = q.strip()

    params: list = []
    where = "deleted_at IS NULL"
    # Without a query, the most frequently inventoried products are the useful
    # default: re-buying a staple then needs no typing at all.
    order_relevance = ""

    if term:
        pattern = f"%{_escape_like(term)}%"
        matches = " OR ".join(f"\"{c}\" LIKE ? ESCAPE '\\'" for c in SEARCH_COLUMNS)
        where += f" AND ({matches})"
        params.extend([pattern] * len(SEARCH_COLUMNS))

        # A name starting with the typed text outranks one merely containing it.
        order_relevance = "CASE WHEN \"product_name_complete\" LIKE ? ESCAPE '\\' THEN 0 ELSE 1 END, "
        prefix_param = f"{_escape_like(term)}%"

    sql = (
        f"SELECT rowid, *, COUNT(*) AS group_count, {_RANK_KEY} AS rank_key "
        f"FROM inventory WHERE {where} "
        'GROUP BY "product_name_complete" COLLATE NOCASE, "cas_numbers" '
        f"ORDER BY {order_relevance}group_count DESC, \"product_name_complete\" COLLATE NOCASE "
        "LIMIT ?"
    )

    if term:
        params.append(prefix_param)
    params.append(limit)

    async with db.execute(sql, params) as cursor:
        rows = await cursor.fetchall()

    groups = []
    for row in rows:
        data = dict(row)
        count = data.pop("group_count")
        data.pop("rank_key", None)
        groups.append({"count": count, "row": data})

    return {"q": term, "returned": len(groups), "groups": groups}
