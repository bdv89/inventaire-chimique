"""Serveur MCP en LECTURE SEULE monte sur /mcp : memes donnees que les routes REST."""
from __future__ import annotations

import base64
import json
import sqlite3

import pytest

HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
EXPECTED_TOOLS = {"search", "get_by_cas", "stock", "suggest"}


def rpc(client, method, params=None, headers=None, _id=1):
    r = client.post(
        "/mcp/",
        json={"jsonrpc": "2.0", "id": _id, "method": method, "params": params or {}},
        headers={**HEADERS, **(headers or {})},
    )
    assert r.status_code == 200, r.text
    return r.json()


def call(client, name, args=None, headers=None):
    res = rpc(client, "tools/call", {"name": name, "arguments": args or {}}, headers)
    return res


def payload(res):
    """Contenu structure renvoye par un outil (liste ou dict)."""
    assert "error" not in res, res
    result = res["result"]
    assert not result.get("isError"), result
    if result.get("structuredContent") is not None:
        sc = result["structuredContent"]
        return sc.get("result", sc) if isinstance(sc, dict) and set(sc) == {"result"} else sc
    return json.loads(result["content"][0]["text"])


def test_tools_list_lecture_seule(client_public):
    names = {t["name"] for t in rpc(client_public, "tools/list")["result"]["tools"]}
    assert names == EXPECTED_TOOLS
    # Garde-fou durable : aucun nom d'ecriture, et icpe_summary n'est pas expose
    assert not any(w in n for n in names for w in ("create", "update", "delete", "upload", "write", "icpe"))


def test_search_identique_a_la_route(client_public):
    rest = client_public.get("/api/search?q=ethanol").json()
    got = payload(call(client_public, "search", {"q": "ethanol"}))
    assert got["total"] == rest["total"] == 1
    assert [r["cas_numbers"] for r in got["rows"]] == [r["cas_numbers"] for r in rest["rows"]]


def test_search_limit_plafonne(client_public):
    got = payload(call(client_public, "search", {"q": "", "limit": 100000}))
    assert got["returned"] <= 200


def test_get_by_cas_existant(client_public):
    got = payload(call(client_public, "get_by_cas", {"cas": "64-17-5"}))
    assert len(got["rows"]) == 1 and got["rows"][0]["product_name_complete"] == "Ethanol"


def test_get_by_cas_exact_pas_de_sous_chaine(client_public, temp_db):
    con = sqlite3.connect(temp_db)
    con.execute("INSERT INTO inventory (cas_numbers, product_name_complete) VALUES ('164-17-5','Autre')")
    con.commit()
    con.close()
    got = payload(call(client_public, "get_by_cas", {"cas": "64-17-5"}))
    assert [r["product_name_complete"] for r in got["rows"]] == ["Ethanol"]


@pytest.mark.parametrize("cas", ["99-99-9", "n'importe quoi", "' OR 1=1 --", ""])
def test_get_by_cas_inconnu_ou_mal_forme_liste_vide(client_public, cas):
    got = payload(call(client_public, "get_by_cas", {"cas": cas}))
    assert got["rows"] == []


def test_stock_identique_a_la_route(client_public):
    assert payload(call(client_public, "stock")) == client_public.get("/api/stock").json()


def test_suggest_identique_a_la_route(client_public):
    rest = client_public.get("/api/suggest?q=eth").json()
    assert payload(call(client_public, "suggest", {"q": "eth"})) == rest


def test_lecture_protegee_sans_en_tete_refuse(client_read_protected):
    res = call(client_read_protected, "search", {"q": "ethanol"})
    assert "error" in res or res["result"].get("isError")


def test_lecture_protegee_avec_en_tete_ok(client_read_protected, read_auth_header):
    got = payload(call(client_read_protected, "search", {"q": "ethanol"}, headers=read_auth_header))
    assert got["total"] == 1


def test_static_toujours_servi(client_public):
    assert client_public.get("/").status_code == 200


def test_aucune_ecriture(client_public, temp_db):
    for name, args in [("search", {"q": "e"}), ("get_by_cas", {"cas": "64-17-5"}), ("stock", {}), ("suggest", {"q": "e"})]:
        call(client_public, name, args)
    con = sqlite3.connect(temp_db)
    try:
        assert con.execute("SELECT COUNT(*) FROM inventory").fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM edit_log").fetchone()[0] == 0
    finally:
        con.close()
