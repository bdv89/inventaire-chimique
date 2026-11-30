"""Tests for the new free-text columns 'reference_person' and 'project_name'.

The backend is schema-dynamic (columns read via PRAGMA table_info per request),
so these columns must be creatable, readable and updatable through the API with
no backend code specific to them. These tests are the regression guard.
"""
from __future__ import annotations


class TestRefProjectColumns:
    def test_columns_endpoint_lists_new_columns(self, client_public):
        resp = client_public.get("/api/columns")
        assert resp.status_code == 200
        cols = resp.json()["columns"]
        assert "reference_person" in cols
        assert "project_name" in cols

    def test_create_and_read_back(self, client_public):
        resp = client_public.post(
            "/api/inventory",
            json={
                "product_name_complete": "Acetone",
                "reference_person": "Alice Martin",
                "project_name": "Sol-gel",
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["success"] is True
        rowid = body["rowid"]

        resp = client_public.get(f"/api/inventory/{rowid}")
        assert resp.status_code == 200
        row = resp.json()["row"]
        assert row["reference_person"] == "Alice Martin"
        assert row["project_name"] == "Sol-gel"

    def test_update_new_columns(self, client_public):
        # Row 1 (Ethanol) exists from the fixture.
        resp = client_public.put(
            "/api/inventory/1",
            json={"reference_person": "Bob Durand", "project_name": "Galvano"},
        )
        assert resp.status_code == 200
        assert resp.json()["success"] is True

        resp = client_public.get("/api/inventory/1")
        row = resp.json()["row"]
        assert row["reference_person"] == "Bob Durand"
        assert row["project_name"] == "Galvano"


class TestCreateMultiple:
    """Creation de N exemplaires identiques en une requete.

    Un flacon = une ligne (regle du recomptage galvano), donc `_count: 5`
    doit produire 5 lignes distinctes et non une ligne a masse multipliee.
    La repetition est faite cote serveur : `POST /api/inventory` est limite a
    10 requetes/minute, boucler cote navigateur consommerait la moitie du
    quota pour 5 flacons et un 429 laisserait une creation partielle.
    """

    PAYLOAD = {
        "product_name_complete": "Acetone",
        "cas_numbers": "67-64-1",
        "mass (g)": "1000",
        "place": "solgel",
    }

    def _count_rows(self, client):
        return client.get("/api/search", params={"q": "Acetone"}).json()["total"]

    def test_count_absent_creates_one(self, client_public):
        """Non-regression : sans `_count`, le comportement est inchange."""
        resp = client_public.post("/api/inventory", json=dict(self.PAYLOAD))
        assert resp.status_code == 200
        body = resp.json()
        assert body["success"] is True
        assert body["rowid"]
        assert body["created"] == 1
        assert self._count_rows(client_public) == 1

    def test_count_creates_n_distinct_rows(self, client_public):
        resp = client_public.post(
            "/api/inventory", json={**self.PAYLOAD, "_count": 5}
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["success"] is True
        assert body["created"] == 5

        rowids = body["rowids"]
        assert len(set(rowids)) == 5
        # `rowid` reste renseigne : edit.js et test_create_and_read_back en dependent.
        assert body["rowid"] == rowids[0]

        for rowid in rowids:
            row = client_public.get(f"/api/inventory/{rowid}").json()["row"]
            assert row["product_name_complete"] == "Acetone"
            assert row["cas_numbers"] == "67-64-1"
            assert row["mass (g)"] == "1000"
            assert row["place"] == "solgel"

    def test_count_is_never_written_as_a_column(self, client_public):
        """`_count` est une cle meta, comme `_version` : jamais une colonne."""
        resp = client_public.post(
            "/api/inventory", json={**self.PAYLOAD, "_count": 3}
        )
        rowid = resp.json()["rowid"]
        row = client_public.get(f"/api/inventory/{rowid}").json()["row"]
        assert "_count" not in row

    def test_count_logs_one_edit_entry_per_row(self, client_public, temp_db):
        import sqlite3

        client_public.post("/api/inventory", json={**self.PAYLOAD, "_count": 5})

        conn = sqlite3.connect(temp_db)
        rows = conn.execute(
            "SELECT inventory_rowid, field_changes FROM edit_log WHERE action = 'create'"
        ).fetchall()
        conn.close()

        assert len(rows) == 5
        assert len({r[0] for r in rows}) == 5
        # Le lot doit rester lisible dans l'audit, pas 5 creations independantes.
        assert all('"_count": 5' in r[1] for r in rows)

    def test_created_rows_are_searchable(self, client_public):
        """L'index FTS doit etre synchronise pour chacune des N lignes."""
        client_public.post("/api/inventory", json={**self.PAYLOAD, "_count": 5})
        assert self._count_rows(client_public) == 5

    def test_invalid_count_is_rejected(self, client_public):
        """Ecriture ouverte sans auth : un `_count` non borne serait une
        creation massive anonyme. Le plafond est le garde-fou."""
        for bad in (0, -1, "abc", 21, 1000000, None):
            resp = client_public.post(
                "/api/inventory", json={**self.PAYLOAD, "_count": bad}
            )
            assert resp.status_code == 200
            assert resp.json()["success"] is False, f"_count={bad!r} accepte"

        # Aucune ligne ne doit avoir ete creee par ces tentatives.
        assert self._count_rows(client_public) == 0


class TestSdsLinkOnCasEdit:
    """Un CAS saisi a la main doit relier la FDS SDS/<cas>-SDS.pdf.

    Le lien FDS affiche vient de `sds_path`, pas de `cas_numbers` : sans
    recalcul, une correction de CAS gardait la FDS de l'ancien produit.
    """

    @staticmethod
    def _sds_root(tmp_path, *cas_list):
        from app.config import get_settings

        (tmp_path / "SDS").mkdir()
        for cas in cas_list:
            (tmp_path / "SDS" / f"{cas}-SDS.pdf").write_bytes(b"%PDF-1.4")
        get_settings().sds_root = tmp_path

    def test_update_cas_links_existing_sds(self, client_public, tmp_path):
        self._sds_root(tmp_path, "67-64-1")
        resp = client_public.put("/api/inventory/1", json={"cas_numbers": "67-64-1"})
        assert resp.json()["success"] is True
        assert "sds_path" in resp.json()["updated_fields"]
        row = client_public.get("/api/inventory/1").json()["row"]
        assert row["sds_path"] == "SDS/67-64-1-SDS.pdf"

    def test_update_cas_without_sds_clears_old_cas_sds(self, client_public, tmp_path):
        self._sds_root(tmp_path, "64-17-5")
        client_public.put("/api/inventory/1", json={"sds_path": "SDS/64-17-5-SDS.pdf"})
        client_public.put("/api/inventory/1", json={"cas_numbers": "67-64-1"})
        row = client_public.get("/api/inventory/1").json()["row"]
        assert row["sds_path"] == ""

    def test_update_cas_keeps_name_based_sds(self, client_public, tmp_path):
        self._sds_root(tmp_path)
        client_public.put("/api/inventory/1", json={"sds_path": "SDS/Gold_Standard-SDS.pdf"})
        client_public.put("/api/inventory/1", json={"cas_numbers": "67-64-1"})
        row = client_public.get("/api/inventory/1").json()["row"]
        assert row["sds_path"] == "SDS/Gold_Standard-SDS.pdf"

    def test_update_other_field_keeps_sds(self, client_public, tmp_path):
        self._sds_root(tmp_path, "67-64-1")
        client_public.put("/api/inventory/1", json={"sds_path": "SDS/64-17-5-SDS.pdf"})
        client_public.put("/api/inventory/1", json={"place": "solgel"})
        row = client_public.get("/api/inventory/1").json()["row"]
        assert row["sds_path"] == "SDS/64-17-5-SDS.pdf"

    def test_create_with_cas_links_sds(self, client_public, tmp_path):
        self._sds_root(tmp_path, "67-64-1")
        resp = client_public.post(
            "/api/inventory",
            json={"product_name_complete": "Acetone", "cas_numbers": "67-64-1"},
        )
        rowid = resp.json()["rowid"]
        row = client_public.get(f"/api/inventory/{rowid}").json()["row"]
        assert row["sds_path"] == "SDS/67-64-1-SDS.pdf"

    def test_upload_sds_links_exact_cas_only(self, client_public, tmp_path):
        """LIKE %CAS% reliait aussi les CAS qui le contiennent (19-77-9 -> 23519-77-9)."""
        self._sds_root(tmp_path)
        other = client_public.post(
            "/api/inventory",
            json={"product_name_complete": "Autre", "cas_numbers": "1164-17-5"},
        ).json()["rowid"]
        resp = client_public.post(
            "/api/upload-sds",
            files={"file": ("64-17-5-SDS.pdf", b"%PDF-1.4", "application/pdf")},
        )
        assert resp.json()["success"] is True
        assert [p["rowid"] for p in resp.json()["matched_products"]] == [1]
        row = client_public.get(f"/api/inventory/{other}").json()["row"]
        assert not row["sds_path"]
