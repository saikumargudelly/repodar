"""Regression tests for production landmines (proxy IP rate limiting, Resend domain guard, Clerk JWKS startup check)."""

import logging
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from starlette.requests import Request

from app.auth import validate_auth_configuration
from app.main import app
from app.services.email_service import is_valid_sender_email, validate_email_config
from app.utils.rate_limit import get_client_ip


def _make_request(headers: list[tuple[bytes, bytes]], client_host: str = "10.0.0.1") -> Request:
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/repos/owner/name/delta-run",
        "headers": headers,
        "client": (client_host, 12345),
    }
    return Request(scope)


def test_get_client_ip_ignores_forged_headers_from_untrusted_client():
    req = _make_request(
        headers=[
            (b"x-forwarded-for", b"1.2.3.4"),
            (b"x-real-ip", b"5.6.7.8"),
        ],
        client_host="198.51.100.7",
    )
    assert get_client_ip(req) == "198.51.100.7"


def test_get_client_ip_walks_xff_right_to_left_from_trusted_proxy():
    req = _make_request(
        headers=[(b"x-forwarded-for", b"9.9.9.9, 203.0.113.5")],
        client_host="127.0.0.1",
    )
    assert get_client_ip(req) == "203.0.113.5"


def test_get_client_ip_skips_trusted_proxies_right_to_left():
    req = _make_request(
        headers=[(b"x-forwarded-for", b"9.9.9.9, 203.0.113.5, 127.0.0.1, ::1")],
        client_host="127.0.0.1",
    )
    assert get_client_ip(req) == "203.0.113.5"


def test_get_client_ip_prefers_x_real_ip_from_trusted_proxy():
    req = _make_request(
        headers=[
            (b"x-forwarded-for", b"9.9.9.9, 203.0.113.5"),
            (b"x-real-ip", b"198.51.100.42"),
        ],
        client_host="127.0.0.1",
    )
    assert get_client_ip(req) == "198.51.100.42"


def test_get_client_ip_respects_custom_trusted_proxy_ips(monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "10.0.0.99, 127.0.0.1")
    req = _make_request(
        headers=[(b"x-forwarded-for", b"9.9.9.9, 203.0.113.5, 10.0.0.99")],
        client_host="10.0.0.99",
    )
    assert get_client_ip(req) == "203.0.113.5"


def test_get_client_ip_falls_back_to_client_host():
    req = _make_request(headers=[], client_host="198.51.100.7")
    assert get_client_ip(req) == "198.51.100.7"


def test_unverified_sender_domains_rejected():
    assert not is_valid_sender_email("alerts@repodar.vercel.app")
    assert not is_valid_sender_email("Repodar <alerts@api.onrender.com>")
    assert not is_valid_sender_email("invalid-email")
    assert is_valid_sender_email("alerts@repodar.io")


def test_subscribe_returns_503_when_resend_key_missing(monkeypatch):
    monkeypatch.setenv("RESEND_API_KEY", "")
    monkeypatch.setenv("RESEND_FROM_EMAIL", "alerts@repodar.io")
    ok, _ = validate_email_config()
    assert not ok

    client = TestClient(app)
    resp = client.post("/subscribe", json={"email": "dev@example.com"})
    assert resp.status_code == 503
    assert resp.json()["detail"] == "Digest emails are temporarily unavailable"


def test_subscribe_returns_503_when_from_domain_unverified(monkeypatch):
    monkeypatch.setenv("RESEND_API_KEY", "re_test_123")
    monkeypatch.setenv("RESEND_FROM_EMAIL", "alerts@repodar.vercel.app")
    ok, _ = validate_email_config()
    assert not ok

    client = TestClient(app)
    resp = client.post("/subscribe", json={"email": "dev@example.com"})
    assert resp.status_code == 503
    assert resp.json()["detail"] == "Digest emails are temporarily unavailable"


def test_validate_auth_configuration_logs_critical_when_missing(monkeypatch, caplog):
    monkeypatch.setenv("CLERK_JWKS_URL", "")
    monkeypatch.setattr("app.auth.CLERK_JWKS_URL", "")
    with caplog.at_level(logging.CRITICAL):
        ok = validate_auth_configuration()
    assert not ok
    assert any(rec.levelno == logging.CRITICAL and "CLERK_JWKS_URL" in rec.message for rec in caplog.records)


def test_overview_exposes_digest_enabled_flag(monkeypatch, db_session):
    import asyncio
    from fastapi_cache import FastAPICache
    from app.database import get_db

    app.dependency_overrides[get_db] = lambda: db_session
    client = TestClient(app)
    try:
        asyncio.run(FastAPICache.clear(namespace="dashboard"))
        monkeypatch.setenv("RESEND_API_KEY", "")
        monkeypatch.setenv("RESEND_FROM_EMAIL", "alerts@repodar.vercel.app")
        resp_disabled = client.get("/dashboard/overview")
        assert resp_disabled.status_code == 200
        assert resp_disabled.json()["digest_enabled"] is False

        asyncio.run(FastAPICache.clear(namespace="dashboard"))
        monkeypatch.setenv("RESEND_API_KEY", "re_test_123")
        monkeypatch.setenv("RESEND_FROM_EMAIL", "alerts@repodar.io")
        resp_enabled = client.get("/dashboard/overview")
        assert resp_enabled.status_code == 200
        assert resp_enabled.json()["digest_enabled"] is True
    finally:
        app.dependency_overrides.clear()
        asyncio.run(FastAPICache.clear(namespace="dashboard"))
