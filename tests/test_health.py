from unittest.mock import MagicMock

import psycopg2


def test_health(monkeypatch, client):
    conn = MagicMock()
    monkeypatch.setattr("app.get_connection", lambda: conn)
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json == {"status": "healthy", "db": "connected"}
    conn.close.assert_called_once()


def test_health_database_down(monkeypatch, client):
    def fail():
        raise psycopg2.OperationalError("timeout")

    monkeypatch.setattr("app.get_connection", fail)
    res = client.get("/health")
    assert res.status_code == 503
    assert res.json == {"status": "unhealthy", "db": "unavailable"}


def test_channel_binding_stripped(monkeypatch):
    from app.db import _get_database_url

    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@h/db?sslmode=require&channel_binding=require")
    assert _get_database_url() == "postgresql://u:p@h/db?sslmode=require"
