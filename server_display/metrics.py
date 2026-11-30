#!/usr/bin/env python3
"""Metrics module for tracking server usage statistics."""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

# Global metrics database path (set by init_metrics_db)
_metrics_db: Path | None = None


def init_metrics_db(db_path: str | Path = "metrics.sqlite") -> None:
    """Initialize the metrics database with required tables."""
    global _metrics_db
    _metrics_db = Path(db_path)

    with sqlite3.connect(_metrics_db) as conn:
        conn.executescript("""
            -- Table agrégée par jour (compteurs cumulatifs)
            CREATE TABLE IF NOT EXISTS metrics_daily (
                date TEXT NOT NULL,
                endpoint TEXT NOT NULL,
                count INTEGER DEFAULT 0,
                PRIMARY KEY (date, endpoint)
            );

            -- Table détaillée pour recherches (top recherches)
            CREATE TABLE IF NOT EXISTS metrics_searches (
                date TEXT NOT NULL,
                query TEXT NOT NULL,
                count INTEGER DEFAULT 0,
                PRIMARY KEY (date, query)
            );

            -- Table détaillée pour SDS (quels CAS consultés)
            CREATE TABLE IF NOT EXISTS metrics_sds (
                date TEXT NOT NULL,
                cas_number TEXT NOT NULL,
                count INTEGER DEFAULT 0,
                PRIMARY KEY (date, cas_number)
            );

            -- Table IPs uniques par jour
            CREATE TABLE IF NOT EXISTS metrics_ips (
                date TEXT NOT NULL,
                ip TEXT NOT NULL,
                first_seen TEXT,
                PRIMARY KEY (date, ip)
            );
        """)
        conn.commit()


def _get_today() -> str:
    """Return today's date as YYYY-MM-DD."""
    return datetime.now().strftime("%Y-%m-%d")


def _get_now() -> str:
    """Return current timestamp as ISO format."""
    return datetime.now().isoformat()


def log_request(endpoint: str, client_ip: str | None = None) -> None:
    """Log a request to an endpoint."""
    if not _metrics_db:
        return

    today = _get_today()

    with sqlite3.connect(_metrics_db) as conn:
        # Increment endpoint counter
        conn.execute("""
            INSERT INTO metrics_daily (date, endpoint, count)
            VALUES (?, ?, 1)
            ON CONFLICT(date, endpoint) DO UPDATE SET count = count + 1
        """, (today, endpoint))

        # Log IP if provided
        if client_ip:
            conn.execute("""
                INSERT INTO metrics_ips (date, ip, first_seen)
                VALUES (?, ?, ?)
                ON CONFLICT(date, ip) DO NOTHING
            """, (today, client_ip, _get_now()))

        conn.commit()


def log_search(query: str) -> None:
    """Log a search query."""
    if not _metrics_db or not query:
        return

    today = _get_today()
    # Normalize query (lowercase, strip)
    query_normalized = query.lower().strip()[:200]  # Limit length

    with sqlite3.connect(_metrics_db) as conn:
        conn.execute("""
            INSERT INTO metrics_searches (date, query, count)
            VALUES (?, ?, 1)
            ON CONFLICT(date, query) DO UPDATE SET count = count + 1
        """, (today, query_normalized))
        conn.commit()


def log_sds_access(cas_number: str) -> None:
    """Log access to an SDS file."""
    if not _metrics_db or not cas_number:
        return

    today = _get_today()
    # Normalize CAS (uppercase, strip)
    cas_normalized = cas_number.upper().strip()

    with sqlite3.connect(_metrics_db) as conn:
        conn.execute("""
            INSERT INTO metrics_sds (date, cas_number, count)
            VALUES (?, ?, 1)
            ON CONFLICT(date, cas_number) DO UPDATE SET count = count + 1
        """, (today, cas_normalized))
        conn.commit()


def get_summary() -> dict[str, Any]:
    """Get overall metrics summary."""
    if not _metrics_db:
        return {"error": "Metrics not initialized"}

    with sqlite3.connect(_metrics_db) as conn:
        # Total hits by endpoint (all time)
        endpoints = conn.execute("""
            SELECT endpoint, SUM(count) as total, MIN(date) as first_seen, MAX(date) as last_seen
            FROM metrics_daily
            GROUP BY endpoint
            ORDER BY total DESC
        """).fetchall()

        # Total unique IPs (all time)
        unique_ips_total = conn.execute("""
            SELECT COUNT(DISTINCT ip) FROM metrics_ips
        """).fetchone()[0]

        # Total unique IPs today
        today = _get_today()
        unique_ips_today = conn.execute("""
            SELECT COUNT(*) FROM metrics_ips WHERE date = ?
        """, (today,)).fetchone()[0]

        # Total searches (all time)
        total_searches = conn.execute("""
            SELECT COALESCE(SUM(count), 0) FROM metrics_searches
        """).fetchone()[0]

        # Total SDS accesses (all time)
        total_sds = conn.execute("""
            SELECT COALESCE(SUM(count), 0) FROM metrics_sds
        """).fetchone()[0]

        # Date range
        date_range = conn.execute("""
            SELECT MIN(date), MAX(date) FROM metrics_daily
        """).fetchone()

    return {
        "endpoints": [
            {"endpoint": e[0], "total": e[1], "first_seen": e[2], "last_seen": e[3]}
            for e in endpoints
        ],
        "unique_ips_total": unique_ips_total,
        "unique_ips_today": unique_ips_today,
        "total_searches": total_searches,
        "total_sds_accesses": total_sds,
        "date_range": {
            "start": date_range[0] if date_range else None,
            "end": date_range[1] if date_range else None,
        },
        "generated_at": _get_now(),
    }


def get_daily_stats(start_date: str | None = None, end_date: str | None = None) -> list[dict]:
    """Get daily statistics within date range."""
    if not _metrics_db:
        return []

    with sqlite3.connect(_metrics_db) as conn:
        query = "SELECT date, endpoint, count FROM metrics_daily WHERE 1=1"
        params = []

        if start_date:
            query += " AND date >= ?"
            params.append(start_date)
        if end_date:
            query += " AND date <= ?"
            params.append(end_date)

        query += " ORDER BY date DESC, count DESC"
        rows = conn.execute(query, params).fetchall()

    return [{"date": r[0], "endpoint": r[1], "count": r[2]} for r in rows]


def get_daily_totals(start_date: str | None = None, end_date: str | None = None) -> list[dict]:
    """Get daily total hits (aggregated across all endpoints)."""
    if not _metrics_db:
        return []

    with sqlite3.connect(_metrics_db) as conn:
        query = """
            SELECT date, SUM(count) as total,
                   (SELECT COUNT(*) FROM metrics_ips WHERE metrics_ips.date = metrics_daily.date) as unique_ips
            FROM metrics_daily
            WHERE 1=1
        """
        params = []

        if start_date:
            query += " AND date >= ?"
            params.append(start_date)
        if end_date:
            query += " AND date <= ?"
            params.append(end_date)

        query += " GROUP BY date ORDER BY date DESC"
        rows = conn.execute(query, params).fetchall()

    return [{"date": r[0], "total": r[1], "unique_ips": r[2]} for r in rows]


def get_top_searches(limit: int = 20, start_date: str | None = None) -> list[dict]:
    """Get top search queries."""
    if not _metrics_db:
        return []

    with sqlite3.connect(_metrics_db) as conn:
        query = """
            SELECT query, SUM(count) as total
            FROM metrics_searches
            WHERE 1=1
        """
        params = []

        if start_date:
            query += " AND date >= ?"
            params.append(start_date)

        query += " GROUP BY query ORDER BY total DESC LIMIT ?"
        params.append(limit)

        rows = conn.execute(query, params).fetchall()

    return [{"query": r[0], "count": r[1]} for r in rows]


def get_top_sds(limit: int = 20, start_date: str | None = None) -> list[dict]:
    """Get top accessed SDS (by CAS number)."""
    if not _metrics_db:
        return []

    with sqlite3.connect(_metrics_db) as conn:
        query = """
            SELECT cas_number, SUM(count) as total
            FROM metrics_sds
            WHERE 1=1
        """
        params = []

        if start_date:
            query += " AND date >= ?"
            params.append(start_date)

        query += " GROUP BY cas_number ORDER BY total DESC LIMIT ?"
        params.append(limit)

        rows = conn.execute(query, params).fetchall()

    return [{"cas_number": r[0], "count": r[1]} for r in rows]
