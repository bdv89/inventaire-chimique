"""Pytest fixtures for server_display tests."""
from __future__ import annotations

import base64
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def temp_db():
    """Create a temporary SQLite database with full schema."""
    import sqlite3

    with tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False) as f:
        db_path = Path(f.name)

    conn = sqlite3.connect(db_path)
    conn.execute("""
        CREATE TABLE inventory (
            cas_numbers TEXT,
            product_name_complete TEXT,
            chemical_name TEXT,
            iupac_name TEXT,
            hazard_statements TEXT,
            hazard_statements_text TEXT,
            precautionary_statements TEXT,
            precautionary_statements_text TEXT,
            pictograms TEXT,
            signal_words TEXT,
            sds_path TEXT,
            hint TEXT,
            storage TEXT,
            reference_person TEXT,
            project_name TEXT,
            place TEXT,
            code_produit TEXT,
            "mass (g)" TEXT,
            "volume (l)" TEXT,
            deleted_at TEXT,
            version INTEGER DEFAULT 1
        )
    """)
    # Create FTS5 virtual table
    conn.execute("""
        CREATE VIRTUAL TABLE inventory_fts USING fts5(
            cas_numbers, product_name_complete, chemical_name,
            content='inventory', content_rowid='rowid'
        )
    """)
    # Audit log table (required by create/update endpoints)
    conn.execute("""
        CREATE TABLE edit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            inventory_rowid INTEGER NOT NULL,
            action TEXT NOT NULL,
            field_changes TEXT,
            user_ip TEXT,
            timestamp TEXT DEFAULT (datetime('now'))
        )
    """)
    conn.execute("""
        INSERT INTO inventory (cas_numbers, product_name_complete, chemical_name)
        VALUES ('64-17-5', 'Ethanol', 'Ethyl alcohol')
    """)
    conn.execute("""
        INSERT INTO inventory_fts (rowid, cas_numbers, product_name_complete, chemical_name)
        VALUES (1, '64-17-5', 'Ethanol', 'Ethyl alcohol')
    """)
    conn.commit()
    conn.close()

    yield db_path

    # Cleanup
    db_path.unlink(missing_ok=True)


@pytest.fixture
def client_public(temp_db, tmp_path):
    """Test client with no read password (public access)."""
    from app.config import init_settings
    from app.main import app, limiter

    init_settings(
        db_path=temp_db,
        edit_password="",
        read_password="",
        metrics_db=tmp_path / "metrics.sqlite",
    )

    # Reset rate limiter for test isolation
    limiter.reset()

    with TestClient(app) as client:
        yield client


@pytest.fixture
def client_read_protected(temp_db, tmp_path):
    """Test client with read password set."""
    from app.config import init_settings
    from app.main import app, limiter

    init_settings(
        db_path=temp_db,
        edit_password="editpwd",
        read_password="readpwd",
        metrics_db=tmp_path / "metrics.sqlite",
    )

    # Reset rate limiter for test isolation
    limiter.reset()

    with TestClient(app) as client:
        yield client


@pytest.fixture
def read_auth_header():
    """Valid Basic Auth header for read password 'readpwd'."""
    credentials = base64.b64encode(b":readpwd").decode("utf-8")
    return {"Authorization": f"Basic {credentials}"}


@pytest.fixture
def invalid_auth_header():
    """Invalid Basic Auth header."""
    credentials = base64.b64encode(b":wrongpassword").decode("utf-8")
    return {"Authorization": f"Basic {credentials}"}
