"""Tests for GET /api/stock - total quantities held per product.

The endpoint answers "how much of this do I own", which the inventory page
cannot: it lists bottles, one row each. Here rows are folded into products.

Two properties of the data drive every test below and must not be papered over:
mass and volume are *mutually exclusive* per row with no density available, so
they are summed into two separate figures and never added together; and the
quantity columns are TEXT holding a handful of typos, so parsing goes through
parse_number() rather than SQL CAST, which would silently read '0,5' as 0.
"""
from __future__ import annotations

import sqlite3


COLS = 'cas_numbers, product_name_complete, place, "mass (g)", "volume (l)", deleted_at'


def _seed(db_path, rows):
    """Insert rows given as tuples matching COLS."""
    conn = sqlite3.connect(db_path)
    conn.executemany(
        f"INSERT INTO inventory ({COLS}) VALUES (?, ?, ?, ?, ?, ?)", rows
    )
    conn.commit()
    conn.close()


def _row(cas="", name="", place="", mass="", volume="", deleted=None):
    return (cas, name, place, mass, volume, deleted)


def _group(payload, name):
    """Return the group presented under this product name, or None."""
    for g in payload["groups"]:
        if g["name"] == name:
            return g
    return None


def _stock(client):
    res = client.get("api/stock")
    assert res.status_code == 200
    return res.json()


def test_two_names_one_cas_merge_into_one_product(client_public, temp_db):
    """A CAS is a molecule: the same one under two names is one stock figure.

    This is the deliberate opposite of /api/suggest, which keeps them apart
    because it clones a *container*. Here we count what we own.
    """
    _seed(temp_db, [
        _row(cas="67-56-1", name="Methanol absolu", volume="1.0"),
        _row(cas="67-56-1", name="Methanol absolu", volume="1.0"),
        _row(cas="67-56-1", name="Methanol technique", volume="0.5"),
    ])

    payload = _stock(client_public)

    # Named after the most frequent name in the group, not the first seen.
    group = _group(payload, "Methanol absolu")
    assert group is not None
    assert group["cas"] == "67-56-1"
    assert group["rows"] == 3
    assert group["volume_l"] == 2.5
    # The merge is visible, not silent.
    assert group["other_names"] == ["Methanol technique"]
    assert _group(payload, "Methanol technique") is None


def test_row_without_cas_is_grouped_by_name_not_dropped(client_public, temp_db):
    """29% of live rows carry no CAS; excluding them would understate stock."""
    _seed(temp_db, [
        _row(name="Crystal Carrier 44", volume="0.25"),
        _row(name="crystal carrier 44", volume="0.5"),
    ])

    group = _group(_stock(client_public), "Crystal Carrier 44")

    assert group is not None
    assert group["cas"] is None
    assert group["rows"] == 2, "name matching must ignore case"
    assert group["volume_l"] == 0.75


def test_placeholder_cas_never_merges_unrelated_products(client_public, temp_db):
    """'-' and '/' sit in cas_numbers. Grouping on them would fuse strangers."""
    _seed(temp_db, [
        _row(cas="-", name="Acide citrique", mass="100"),
        _row(cas="/", name="Soude en pastilles", mass="500"),
        _row(cas="203-473-3", name="Toluene technique", volume="2.5"),
    ])

    payload = _stock(client_public)

    for name in ("Acide citrique", "Soude en pastilles", "Toluene technique"):
        group = _group(payload, name)
        assert group is not None, f"{name} must survive as its own product"
        assert group["cas"] is None, "an EC number or a dash is not a CAS"
        assert group["rows"] == 1


def test_mass_and_volume_are_summed_separately(client_public, temp_db):
    """No density in the database: 500 g and 1 L cannot become one number."""
    _seed(temp_db, [
        _row(cas="7647-01-0", name="Acide chlorhydrique 37%", mass="1000"),
        _row(cas="7647-01-0", name="Acide chlorhydrique 37%", volume="2.5"),
    ])

    group = _group(_stock(client_public), "Acide chlorhydrique 37%")

    assert group["rows"] == 2
    assert group["mass_g"] == 1000.0
    assert group["volume_l"] == 2.5


def test_dirty_quantity_values_are_parsed_not_zeroed(client_public, temp_db):
    """The six known typos in production. SQL CAST reads three of them wrong."""
    _seed(temp_db, [
        _row(cas="10476-85-4", name="Strontium chloride", mass="100g"),
        _row(cas="10476-85-4", name="Strontium chloride", mass="2 000"),
        _row(cas="12069-69-1", name="Copper carbonate", volume="0,5"),
        _row(cas="12069-69-1", name="Copper carbonate", volume="O.25"),
    ])

    payload = _stock(client_public)

    assert _group(payload, "Strontium chloride")["mass_g"] == 2100.0
    assert _group(payload, "Copper carbonate")["volume_l"] == 0.75


def test_place_variants_collapse_onto_one_column(client_public, temp_db):
    """112 raw place values, ~30 real cupboards. Only the first segment counts."""
    _seed(temp_db, [
        _row(cas="7647-14-5", name="Chlorure de sodium", place="SMPC/LC/Armoire 2", mass="500"),
        _row(cas="7647-14-5", name="Chlorure de sodium", place="SMPC/Labo chimie/Armoire 2", mass="250"),
        _row(cas="7647-14-5", name="Chlorure de sodium", place="galvano", mass="1000"),
    ])

    group = _group(_stock(client_public), "Chlorure de sodium")

    assert group["places"]["smpc"]["rows"] == 2
    assert group["places"]["smpc"]["mass_g"] == 750.0
    assert group["places"]["galvano"]["mass_g"] == 1000.0
    assert group["mass_g"] == 1750.0


def test_unknown_place_lands_in_autre_and_stays_in_the_total(client_public, temp_db):
    """icpe.py silently drops unmatched places. A stock total must not."""
    _seed(temp_db, [
        _row(cas="7732-18-5", name="Eau distillee", place="Hangar a licorne", volume="5"),
        _row(cas="7732-18-5", name="Eau distillee", place="", volume="1"),
    ])

    group = _group(_stock(client_public), "Eau distillee")

    assert group["volume_l"] == 6.0
    assert group["places"]["autre"]["rows"] == 2
    assert group["places"]["autre"]["volume_l"] == 6.0


def test_soft_deleted_rows_are_excluded(client_public, temp_db):
    """323 rows carry a deleted_at timestamp; they are not stock any more."""
    _seed(temp_db, [
        _row(cas="1310-73-2", name="Soude", mass="1000"),
        _row(cas="1310-73-2", name="Soude", mass="5000", deleted="2026-08-07T15:54:31"),
    ])

    group = _group(_stock(client_public), "Soude")

    assert group["rows"] == 1
    assert group["mass_g"] == 1000.0


def test_rows_without_quantity_are_counted_so_totals_can_be_read(client_public, temp_db):
    """65 live rows hold neither mass nor volume: a total under-reports stock."""
    _seed(temp_db, [
        _row(cas="108-88-3", name="Toluene", volume="2.5"),
        _row(cas="108-88-3", name="Toluene"),
        _row(cas="108-88-3", name="Toluene", mass="0"),
    ])

    payload = _stock(client_public)
    group = _group(payload, "Toluene")

    assert group["rows"] == 3
    assert group["volume_l"] == 2.5
    assert group["no_qty_rows"] == 2, "an empty row and a zeroed one both count"
    assert payload["totals"]["no_qty_rows"] >= 2


def test_totals_match_the_sum_of_the_groups(client_public, temp_db):
    """The header figures and the table must not tell two different stories."""
    _seed(temp_db, [
        _row(cas="64-19-7", name="Acide acetique", place="solgel", volume="1.0"),
        _row(cas="7440-22-4", name="Argent", place="chips", mass="250"),
        _row(name="Produit sans CAS", place="galvano", mass="500"),
    ])

    payload = _stock(client_public)
    totals = payload["totals"]

    assert totals["groups"] == len(payload["groups"])
    assert totals["rows"] == sum(g["rows"] for g in payload["groups"])
    assert round(totals["mass_g"], 6) == round(sum(g["mass_g"] for g in payload["groups"]), 6)
    assert round(totals["volume_l"], 6) == round(sum(g["volume_l"] for g in payload["groups"]), 6)
    assert payload["place_groups"] == ["smpc", "galvano", "solgel", "chips", "autre"]


def test_read_password_protects_the_page(client_read_protected, read_auth_header):
    """Aligned on /api/search and /api/suggest, not on /api/icpe-summary."""
    assert client_read_protected.get("api/stock").status_code == 401
    assert client_read_protected.get("api/stock", headers=read_auth_header).status_code == 200
