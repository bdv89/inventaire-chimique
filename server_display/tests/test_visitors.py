"""Compteur de visiteurs uniques : une machine = un visiteur, quelles que soient ses IP."""
from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

PROXY = "testclient"  # request.client.host du TestClient


@pytest.fixture
def make_client(temp_db, tmp_path):
    def _make(**overrides):
        from app.config import init_settings
        from app.main import app, limiter

        init_settings(db_path=temp_db, metrics_db=tmp_path / "metrics.sqlite", **overrides)
        limiter.reset()
        return TestClient(app)

    return _make


def total(client) -> int:
    return client.get("/api/metrics/summary").json()["unique_ips_total"]


def hit(client, ip=None, keep_cookie=True):
    headers = {"X-Forwarded-For": ip} if ip else {}
    if not keep_cookie:
        client.cookies.clear()
    return client.get("/api/search?q=ethanol", headers=headers)


def test_meme_machine_plusieurs_ip_compte_pour_un(make_client):
    with make_client(trusted_proxies=PROXY) as c:
        c.get("/")  # pose le cookie visitor_id
        for ip in ("10.0.0.1", "10.0.0.2", "10.0.0.3"):
            hit(c, ip)
        assert total(c) == 1


def test_deux_machines_meme_ip_comptent_pour_deux(make_client):
    with make_client(trusted_proxies=PROXY) as a, make_client(trusted_proxies=PROXY) as b:
        a.get("/")
        b.get("/")
        hit(a, "10.0.0.9")
        hit(b, "10.0.0.9")
        assert total(a) == 2


def test_sans_cookie_repli_sur_ip(make_client):
    with make_client(trusted_proxies=PROXY) as c:
        hit(c, "10.0.0.1", keep_cookie=False)
        hit(c, "10.0.0.1", keep_cookie=False)
        hit(c, "10.0.0.2", keep_cookie=False)
        assert total(c) == 2


def test_cookie_pose_httponly_samesite(make_client):
    with make_client() as c:
        r = c.get("/")
        sc = r.headers["set-cookie"].lower()
        assert "visitor_id=" in sc and "httponly" in sc and "samesite=lax" in sc


def test_cookie_invalide_ignore(make_client):
    with make_client(trusted_proxies=PROXY) as c:
        c.cookies.set("visitor_id", "<script>x</script>")
        hit(c, "10.0.0.1", keep_cookie=True)
        assert total(c) == 1  # compte l'IP, pas la valeur du cookie


@pytest.mark.parametrize("ip", ["testclient", "127.0.0.1", "::1", "169.254.12.3"])
def test_ip_parasites_non_comptees(make_client, ip):
    with make_client(trusted_proxies=PROXY) as c:
        hit(c, ip, keep_cookie=False)
        assert total(c) == 0


def test_ip_ignoree_configurable(make_client):
    with make_client(trusted_proxies=PROXY, ignored_ips="10.0.0.5") as c:
        hit(c, "10.0.0.5", keep_cookie=False)
        assert total(c) == 0


def test_x_forwarded_for_ignore_si_client_non_fiable(make_client):
    """Un client direct ne peut pas fabriquer des IP : le compteur reste vide ('testclient' ignore)."""
    with make_client() as c:  # trusted_proxies par defaut = loopback seulement
        for i in range(5):
            hit(c, f"10.9.9.{i}", keep_cookie=False)
        assert total(c) == 0


def test_x_forwarded_for_honore_si_proxy_de_confiance(make_client):
    with make_client(trusted_proxies=PROXY) as c:
        hit(c, "10.1.1.1", keep_cookie=False)
        assert total(c) == 1


def test_migration_ancienne_table(tmp_path, temp_db):
    """Une base de metrics existante (sans visitor_id) est migree sans perte."""
    path = tmp_path / "metrics.sqlite"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE metrics_ips (date TEXT NOT NULL, ip TEXT NOT NULL, first_seen TEXT, PRIMARY KEY (date, ip))")
    con.executemany("INSERT INTO metrics_ips VALUES (?,?,?)", [("2026-02-23", "10.0.0.1", "x"), ("2026-02-24", "10.0.0.2", "x")])
    con.commit()
    con.close()
    from app.config import init_settings
    from app.main import app

    init_settings(db_path=temp_db, metrics_db=path)
    with TestClient(app) as c:
        assert total(c) == 2


# --- Utilisateurs réguliers : >= 3 jours distincts, encore actifs sur les 60 derniers jours ---

from datetime import date, timedelta


def seed(client, rows):
    """Insere des lignes (jours_avant_aujourdhui, ip, visitor_id) dans la base de metriques du client."""
    from app.config import get_settings

    con = sqlite3.connect(get_settings().metrics_db)
    for ago, ip, vid in rows:
        d = (date.today() - timedelta(days=ago)).isoformat()
        con.execute("INSERT OR IGNORE INTO metrics_ips (date, ip, first_seen, visitor_id) VALUES (?,?,?,?)", (d, ip, d, vid))
    con.commit()
    con.close()


def regular(client) -> int:
    return client.get("/api/metrics/summary").json()["regular_users"]


def test_reguliers_seuil_trois_jours(make_client):
    with make_client() as c:
        seed(c, [(1, "10.0.0.1", ""), (5, "10.0.0.1", ""), (9, "10.0.0.1", ""),   # 3 jours -> regulier
                 (1, "10.0.0.2", ""), (5, "10.0.0.2", "")])                       # 2 jours -> non
        assert regular(c) == 1


def test_reguliers_doivent_etre_actifs_recemment(make_client):
    with make_client() as c:
        seed(c, [(70, "10.0.0.1", ""), (80, "10.0.0.1", ""), (90, "10.0.0.1", "")])  # tout > 60 j
        assert regular(c) == 0


def test_reguliers_une_machine_plusieurs_ip(make_client):
    vid = "a" * 32
    with make_client() as c:
        seed(c, [(1, "10.0.0.1", vid), (5, "10.0.0.2", vid), (9, "10.0.0.3", vid)])  # 3 IP, 1 machine, 3 jours
        assert regular(c) == 1
        assert total(c) == 1


def test_reguliers_ignorent_les_ip_parasites_meme_historiques(make_client):
    with make_client(ignored_ips="10.0.0.9") as c:
        seed(c, [(d, ip, "") for ip in ("testclient", "127.0.0.1", "10.0.0.9") for d in (1, 5, 9)])
        assert regular(c) == 0
        assert total(c) == 0  # le cumul n'inclut plus les parasites historiques


def test_pages_affichent_les_reguliers(make_client):
    with make_client() as c:
        assert "Utilisateurs réguliers" in c.get("/icpe.html").text
        assert 'id="regular-users"' in c.get("/metrics.html").text
        assert "regular_users" in c.get("/icpe-app.js").text
        assert "regular_users" in c.get("/metrics-app.js").text
