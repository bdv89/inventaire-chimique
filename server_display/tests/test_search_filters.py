"""Tests for the per-column filters of GET /api/search (f_<column>=text).

Filters are AND-combined with each other and with the global search `q`, match with
LIKE %text%, and target what the cell displays (e.g. "Produit / Chimie" also covers
chemical_name and code_produit).
"""
from __future__ import annotations

import sqlite3


def _seed(db_path):
    conn = sqlite3.connect(db_path)
    rows = [
        # cas, product, chemical, place, hazard_statements, code, mass, deleted_at
        ("67-64-1", "Acetone", "Propanone", "Sol-gel", "H225", "B2", "500", None),
        ("7664-93-9", "Acide sulfurique", "Sulfuric acid", "SMPC/Galvano", "H314", "LC416", "1000", None),
        ("7791-20-0", "Nickel chloride", "Nickel dichloride", "Sol-gel", "H350i, H301", "", "250", None),
        ("7791-20-0", "Nickel chloride supprime", "", "Sol-gel", "H350i", "", "", "2026-01-01"),
    ]
    conn.executemany(
        "INSERT INTO inventory (cas_numbers, product_name_complete, chemical_name, place, "
        'hazard_statements, code_produit, "mass (g)", deleted_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
        rows,
    )
    conn.commit()
    conn.close()


def _names(client, **params):
    payload = client.get("api/search", params=params).json()
    names = sorted(r["product_name_complete"] for r in payload["rows"])
    assert payload["total"] == len(names)
    return names


def test_single_column_filter(client_public, temp_db):
    _seed(temp_db)
    assert _names(client_public, f_cas_numbers="7791") == ["Nickel chloride"]


def test_filters_are_and_combined(client_public, temp_db):
    _seed(temp_db)
    assert _names(client_public, f_place="sol-gel") == ["Acetone", "Nickel chloride"]
    assert _names(client_public, f_place="sol-gel", f_hazard_statements_text="H350") == [
        "Nickel chloride"
    ]


def test_filter_combined_with_global_search(client_public, temp_db):
    _seed(temp_db)
    # Only the fixture's own "Ethanol" row is in the test FTS index (no sync triggers).
    assert _names(client_public, q="ethanol") == ["Ethanol"]
    assert _names(client_public, q="ethanol", f_cas_numbers="64-17") == ["Ethanol"]
    assert _names(client_public, q="ethanol", f_place="sol") == []


def test_virtual_columns_cover_displayed_fields(client_public, temp_db):
    _seed(temp_db)
    assert _names(client_public, f_product_name_complete="LC416") == ["Acide sulfurique"]
    assert _names(client_public, f_product_name_complete="propanone") == ["Acetone"]
    assert _names(client_public, f_mass_volume="1000") == ["Acide sulfurique"]


def test_unknown_column_is_ignored(client_public, temp_db):
    _seed(temp_db)
    all_names = _names(client_public)
    assert _names(client_public, **{'f_x" OR 1=1 --': "zzz"}) == all_names
    assert _names(client_public, f_cas_numbers="") == all_names


def test_soft_deleted_rows_stay_hidden(client_public, temp_db):
    _seed(temp_db)
    assert "Nickel chloride supprime" not in _names(client_public, f_place="sol")
