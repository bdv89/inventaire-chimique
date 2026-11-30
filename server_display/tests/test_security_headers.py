"""Tests for security headers (TDD - RED phase).

These tests verify that security headers are present in responses.
"""
from __future__ import annotations


class TestSecurityHeaders:
    """Tests for HTTP security headers."""

    def test_x_content_type_options(self, client_public):
        """X-Content-Type-Options should be nosniff."""
        resp = client_public.get("/api/search?q=test")
        assert resp.headers.get("X-Content-Type-Options") == "nosniff"

    def test_x_frame_options(self, client_public):
        """X-Frame-Options should prevent framing."""
        resp = client_public.get("/api/search?q=test")
        assert resp.headers.get("X-Frame-Options") in ("DENY", "SAMEORIGIN")

    def test_x_xss_protection(self, client_public):
        """X-XSS-Protection should be enabled."""
        resp = client_public.get("/api/search?q=test")
        header = resp.headers.get("X-XSS-Protection", "")
        assert "1" in header


class TestHtmlNotCached:
    """Les pages HTML sont revalidees a chaque chargement : sans cela un navigateur garde
    l'ancien icpe.html (sans onglets ni mode sombre) apres une mise a jour."""

    def test_html_pages_revalidate(self, client_public):
        for path in ("/", "/icpe.html", "/metrics.html", "/stock.html"):
            resp = client_public.get(path)
            assert resp.status_code == 200, path
            assert "no-cache" in resp.headers.get("Cache-Control", ""), path

    def test_assets_keep_their_cache_busting(self, client_public):
        """JS/CSS sont versionnes par ?v=N : pas de no-cache sur eux."""
        resp = client_public.get("/help.js")
        assert "no-cache" not in resp.headers.get("Cache-Control", "")

    def test_visitor_cookie_still_set_on_html(self, client_public):
        """no-cache ne doit pas empecher le cookie de mesure (Set-Cookie)."""
        resp = client_public.get("/icpe.html")
        assert "visitor_id=" in resp.headers.get("set-cookie", "")
