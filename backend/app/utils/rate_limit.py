"""Proxy-aware rate-limiting helpers for slowapi."""

import os

from fastapi import Request

DEFAULT_TRUSTED_PROXY_IPS = "127.0.0.1,::1"


def _get_trusted_proxy_ips() -> set[str]:
    raw = os.getenv("TRUSTED_PROXY_IPS", DEFAULT_TRUSTED_PROXY_IPS)
    return {ip.strip() for ip in raw.split(",") if ip.strip()}


def get_client_ip(request: Request) -> str:
    """
    Resolve the real client IP safely behind an OCI reverse proxy (Nginx/Caddy).

    Only trusts proxy headers when request.client.host is in TRUSTED_PROXY_IPS.
    When behind a trusted proxy, prefers X-Real-IP if present; otherwise walks
    X-Forwarded-For from right to left and returns the first untrusted IP.
    """
    client_host = request.client.host.strip() if request.client and request.client.host else ""
    trusted_proxies = _get_trusted_proxy_ips()

    if client_host and client_host in trusted_proxies:
        real_ip = (request.headers.get("X-Real-IP") or "").strip()
        if real_ip:
            return real_ip

        forwarded_for = (request.headers.get("X-Forwarded-For") or "").strip()
        if forwarded_for:
            for raw_ip in reversed(forwarded_for.split(",")):
                ip = raw_ip.strip()
                if ip and ip not in trusted_proxies:
                    return ip

    return client_host or "127.0.0.1"
