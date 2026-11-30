"""Tests for GET /api/suggest - the product template picker.

The endpoint groups existing inventory rows by (product name, CAS) and returns,
for each group, the count and a single *representative* row: the one with the
most safety fields filled, most recent on a tie. Cloning a group must never
hand back an empty row when a rich one exists in the same group.
"""
from __future__ import annotations

import sqlite3


COLS = (
    "cas_numbers, product_name_complete, chemical_name, pictograms, "
    "hazard_statements, precautionary_statements, sds_path, place, code_produit, deleted_at"
)


def _seed(db_path, rows):
    """Insert rows given as tuples matching COLS."""
    conn = sqlite3.connect(db_path)
    conn.executemany(
        f"INSERT INTO inventory ({COLS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows
    )
    conn.commit()
    conn.close()


def _row(cas="", name="", chem="", pictos="", h="", p="", sds="", place="", code="", deleted=None):
    return (cas, name, chem, pictos, h, p, sds, place, code, deleted)


def _group(payload, name):
    """Return the group whose representative row carries this product name."""
    for g in payload["groups"]:
        if g["row"]["product_name_complete"] == name:
            return g
    return None


def test_groups_by_name_and_cas(client_public, temp_db):
    """Same CAS under two different names = two groups, each with its count."""
    _seed(temp_db, [
        _row(cas="64-17-5", name="Ethanol absolu", place="Sol-gel"),
        _row(cas="64-17-5", name="Ethanol absolu", place="Chips"),
        _row(cas="64-17-5", name="Ethanol absolu", place="SMPC"),
        _row(cas="64-17-5", name="Ethanol technique"),
        _row(cas="64-17-5", name="Ethanol technique"),
    ])

    payload = client_public.get("api/suggest", params={"q": "ethanol abs"}).json()

    absolu = _group(payload, "Ethanol absolu")
    assert absolu is not None
    assert absolu["count"] == 3
    assert absolu["row"]["cas_numbers"] == "64-17-5"


def test_matches_name_cas_and_code_produit(client_public, temp_db):
    """The three entry points agreed on: name, CAS, internal product code."""
    _seed(temp_db, [_row(cas="141-43-5", name="Ethanolamine", code="LC416")])

    by_name = client_public.get("api/suggest", params={"q": "ethanolam"}).json()
    by_cas = client_public.get("api/suggest", params={"q": "141-43-5"}).json()
    by_code = client_public.get("api/suggest", params={"q": "LC416"}).json()

    for payload in (by_name, by_cas, by_code):
        assert _group(payload, "Ethanolamine") is not None


def test_representative_row_is_the_richest(client_public, temp_db):
    """A group of 3 where only one row carries safety data must return that one."""
    _seed(temp_db, [
        _row(cas="67-63-0", name="Isopropanol"),
        _row(cas="67-63-0", name="Isopropanol", pictos="GHS02,GHS07",
             h="H225,H319", p="P210", sds="isopropanol.pdf"),
        _row(cas="67-63-0", name="Isopropanol"),
    ])

    payload = client_public.get("api/suggest", params={"q": "isopropanol"}).json()
    group = _group(payload, "Isopropanol")

    assert group["count"] == 3
    assert group["row"]["pictograms"] == "GHS02,GHS07"
    assert group["row"]["hazard_statements"] == "H225,H319"
    assert group["row"]["sds_path"] == "isopropanol.pdf"


def test_representative_tiebreak_prefers_most_recent(client_public, temp_db):
    """Equally rich rows: the most recently inserted one wins."""
    _seed(temp_db, [
        _row(cas="7791-20-0", name="Nickel chloride", pictos="GHS08", place="ancien"),
        _row(cas="7791-20-0", name="Nickel chloride", pictos="GHS08", place="recent"),
    ])

    payload = client_public.get("api/suggest", params={"q": "nickel"}).json()

    assert _group(payload, "Nickel chloride")["row"]["place"] == "recent"


def test_empty_query_returns_most_frequent_first(client_public, temp_db):
    """No query = the templates worth reusing, most used first."""
    _seed(temp_db, [
        _row(cas="1310-73-2", name="Soude", pictos="GHS05"),
        _row(cas="1310-73-2", name="Soude", pictos="GHS05"),
        _row(cas="1310-73-2", name="Soude", pictos="GHS05"),
        _row(cas="7647-01-0", name="Acide chlorhydrique"),
    ])

    payload = client_public.get("api/suggest").json()
    counts = [g["count"] for g in payload["groups"]]

    assert payload["groups"][0]["row"]["product_name_complete"] == "Soude"
    assert counts == sorted(counts, reverse=True)


def test_deleted_rows_are_excluded(client_public, temp_db):
    """Soft-deleted rows must not be offered as templates, nor counted."""
    _seed(temp_db, [
        _row(cas="75-09-2", name="Dichloromethane"),
        _row(cas="75-09-2", name="Dichloromethane", deleted="2026-01-01T00:00:00"),
    ])

    payload = client_public.get("api/suggest", params={"q": "dichloro"}).json()

    assert _group(payload, "Dichloromethane")["count"] == 1


def test_limit_is_honoured_and_capped(client_public, temp_db):
    _seed(temp_db, [_row(cas=f"{i}-00-0", name=f"Produit {i}") for i in range(30)])

    assert len(client_public.get("api/suggest", params={"limit": 5}).json()["groups"]) == 5

    capped = client_public.get("api/suggest", params={"limit": 999}).json()
    assert len(capped["groups"]) <= 50


def test_like_wildcards_are_escaped(client_public, temp_db):
    """A bare '%' is a literal, not 'match everything'."""
    _seed(temp_db, [_row(cas="64-17-5", name="Ethanol absolu")])

    payload = client_public.get("api/suggest", params={"q": "%"}).json()

    assert payload["groups"] == []


def test_read_password_protects_suggest(client_read_protected, read_auth_header):
    """Same read protection as /api/search - it exposes the same data."""
    assert client_read_protected.get("api/suggest").status_code == 401
    assert client_read_protected.get("api/suggest", headers=read_auth_header).status_code == 200
