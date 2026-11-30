"""Tests de l'onglet Impression : emplacements normalises, filtre ?loc=, QR SVG."""
from __future__ import annotations

import sqlite3


def _seed_locations(db_path):
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE locations (id TEXT PRIMARY KEY, label TEXT NOT NULL, created_at TEXT)")
    conn.execute("ALTER TABLE inventory ADD COLUMN location_id TEXT")
    conn.executemany(
        "INSERT INTO locations (id, label) VALUES (?, ?)",
        [("smpc-lc-armoire-1", "SMPC / Labo chimie / Armoire 1"),
         ("smpc-lc-armoire-10", "SMPC / Labo chimie / Armoire 10")],
    )
    conn.executemany(
        "INSERT INTO inventory (product_name_complete, location_id, deleted_at) VALUES (?, ?, ?)",
        [("Acetone", "smpc-lc-armoire-1", None),
         ("Toluene", "smpc-lc-armoire-10", None),
         ("Supprime", "smpc-lc-armoire-1", "2026-01-01")],
    )
    conn.commit()
    conn.close()


def test_locations_without_table_is_empty(client_public):
    assert client_public.get("api/locations").json() == {"locations": []}


def test_locations_count_active_rows(client_public, temp_db):
    _seed_locations(temp_db)
    locs = {l["id"]: l["count"] for l in client_public.get("api/locations").json()["locations"]}
    assert locs == {"smpc-lc-armoire-1": 1, "smpc-lc-armoire-10": 1}


def test_search_loc_is_exact_match(client_public, temp_db):
    _seed_locations(temp_db)
    rows = client_public.get("api/search", params={"loc": "smpc-lc-armoire-1"}).json()["rows"]
    # 'armoire-1' ne doit pas ramener 'armoire-10', ni la ligne supprimee.
    assert [r["product_name_complete"] for r in rows] == ["Acetone"]


def test_search_loc_ignored_before_migration(client_public):
    payload = client_public.get("api/search", params={"loc": "x"}).json()
    assert payload["total"] == 1


def test_qr_svg(client_public):
    resp = client_public.get("api/qr.svg", params={"data": "http://serveur/inventory/?loc=a"})
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("image/svg+xml")
    assert b"<svg" in resp.content


def test_qr_svg_rejects_huge_payload(client_public):
    assert client_public.get("api/qr.svg", params={"data": "x" * 501}).status_code == 400


def test_print_config(client_public):
    assert client_public.get("api/print-config").json() == {"qr_base_url": ""}
