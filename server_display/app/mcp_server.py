"""Serveur MCP de l'inventaire : LECTURE SEULE, monte sur /mcp.

Permet a une LLM de consulter l'inventaire (`claude mcp add --transport http inventaire
<URL>/mcp`). Chaque outil appelle la route REST correspondante via un client ASGI interne :
un seul chemin de code, donc memes donnees, meme protection de lecture (--read-password,
l'en-tete Authorization recu est transmis), memes metriques.

Choix volontaires :
- AUCUN outil d'ecriture : l'ecriture REST est ouverte sans authentification, le MCP ne
  doit pas devenir une seconde porte (tests/test_mcp.py verrouille la liste des outils).
- `icpe_summary` n'est PAS expose : sa route n'appelle pas check_read_auth, il
  contournerait --read-password.
- Les appels internes partagent un seul quota slowapi (60/min) : l'IP vue est celle du
  transport ASGI. Accepte tant que le MCP reste un usage de laboratoire.
"""
from __future__ import annotations

import re
from typing import Any

import httpx
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.transport_security import TransportSecuritySettings

MAX_LIMIT = 200
_CAS_RE = re.compile(r"^\d{2,7}-\d{2}-\d$")

# stateless + json_response : un POST = une reponse, pas de session ni de flux SSE a
# garder ouvert derriere nginx. DNS rebinding : le serveur est joint par son nom de
# machine derriere un proxy, la liste d'hotes autorises ne s'applique pas ici.
def create_mcp() -> FastMCP:
    """Instance neuve : session_manager.run() ne peut servir qu'une fois par instance
    (le lifespan et les tests redemarrent l'app plusieurs fois dans un meme processus)."""
    mcp = FastMCP(
    "inventaire",
    streamable_http_path="/",
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    for tool in (search, get_by_cas, stock, suggest):
        mcp.tool()(tool)
    return mcp


async def _get(path: str, params: dict[str, Any], ctx: Context) -> Any:
    from app.main import app  # import tardif : app.main importe ce module

    headers = {}
    try:
        auth = ctx.request_context.request.headers.get("authorization")
        if auth:
            headers["Authorization"] = auth
    except Exception:
        pass
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://inventaire") as client:
        r = await client.get(path, params=params, headers=headers)
    if r.status_code != 200:
        raise ValueError(f"{path} : HTTP {r.status_code} {r.text[:200]}")
    return r.json()


async def search(ctx: Context, q: str = "", loc: str = "", limit: int = 50, offset: int = 0) -> dict:
    """Cherche dans l'inventaire (nom, CAS, formule). `loc` filtre par site. Max 200 lignes."""
    limit = max(1, min(limit, MAX_LIMIT))
    return await _get("/api/search", {"q": q, "loc": loc, "limit": limit, "offset": max(0, offset)}, ctx)


async def get_by_cas(ctx: Context, cas: str) -> dict:
    """Tous les flacons d'un numero CAS exact (ex. 64-17-5). Liste vide si inconnu ou mal forme."""
    cas = cas.strip()
    if not _CAS_RE.match(cas):
        return {"rows": [], "total": 0, "returned": 0}
    res = await _get("/api/search", {"f_cas_numbers": cas, "limit": MAX_LIMIT}, ctx)
    # Le filtre REST est un LIKE %x% : on garde seulement le CAS exact (164-17-5 != 64-17-5).
    res["rows"] = [
        row for row in res["rows"]
        if cas in [c.strip() for c in (row.get("cas_numbers") or "").split(",")]
    ]
    res["returned"] = res["total"] = len(res["rows"])
    return res


async def stock(ctx: Context) -> dict:
    """Stock par produit : nombre de flacons, masse, volume, repartition par site."""
    return await _get("/api/stock", {}, ctx)


async def suggest(ctx: Context, q: str = "", limit: int = 20) -> Any:
    """Modeles de flacons existants (nom, CAS) proches de `q`."""
    return await _get("/api/suggest", {"q": q, "limit": max(1, min(limit, MAX_LIMIT))}, ctx)
