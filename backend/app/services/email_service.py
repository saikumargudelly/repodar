import logging
import os
from typing import Iterable, Optional

import httpx

logger = logging.getLogger(__name__)

FRONTEND_URL = os.getenv("FRONTEND_URL", "https://repodar.vercel.app").rstrip("/")
RESEND_API_KEY = os.getenv("RESEND_API_KEY", "")
FROM_EMAIL = os.getenv("RESEND_FROM_EMAIL", "alerts@repodar.vercel.app")
UNVERIFIED_FROM_SUFFIXES = (".vercel.app", ".onrender.com")


def _get_resend_api_key() -> str:
    return os.getenv("RESEND_API_KEY") if "RESEND_API_KEY" in os.environ else RESEND_API_KEY


def _get_from_email() -> str:
    return os.getenv("RESEND_FROM_EMAIL") if "RESEND_FROM_EMAIL" in os.environ else FROM_EMAIL


def _extract_email_domain(address: str) -> str:
    addr = address.strip()
    if "<" in addr and ">" in addr:
        addr = addr.split("<", 1)[1].split(">", 1)[0].strip()
    if "@" not in addr:
        return ""
    return addr.rsplit("@", 1)[1].lower().strip()


def is_valid_sender_email(from_email: str) -> bool:
    """Return False if sender domain is missing or uses an unverified platform domain."""
    domain = _extract_email_domain(from_email)
    if not domain:
        return False
    return not any(domain.endswith(suffix) for suffix in UNVERIFIED_FROM_SUFFIXES)


def validate_email_config() -> tuple[bool, Optional[str]]:
    """Validate Resend API key and sender domain; logs explicit errors on misconfiguration."""
    api_key = _get_resend_api_key().strip()
    from_email = _get_from_email().strip()
    if not api_key:
        logger.warning("RESEND_API_KEY not set — email delivery is unavailable")
        return False, "RESEND_API_KEY not configured"
    if not is_valid_sender_email(from_email):
        domain = _extract_email_domain(from_email) or from_email
        logger.error(
            "RESEND_FROM_EMAIL (%s) uses an unverified or invalid domain (%s); "
            "Resend rejects *.vercel.app and *.onrender.com domains.",
            from_email,
            domain,
        )
        return False, f"RESEND_FROM_EMAIL uses unverified domain: {domain}"
    return True, None


async def send_email(to_email: str, subject: str, html: str, text: Optional[str] = None) -> tuple[bool, Optional[str]]:
    """Send an email asynchronously via Resend if configured."""
    ok, err = validate_email_config()
    if not ok:
        return False, err

    api_key = _get_resend_api_key().strip()
    from_email = _get_from_email().strip()

    payload = {
        "from": from_email,
        "to": [to_email],
        "subject": subject,
        "html": html,
    }
    if text:
        payload["text"] = text

    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                "https://api.resend.com/emails",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=15.0,
            )
        if response.status_code in (200, 201):
            return True, None
        return False, f"HTTP {response.status_code}: {response.text[:200]}"
    except Exception as exc:
        logger.error("Email send failed: %s", exc)
        return False, str(exc)


def build_watchlist_alert_email(repo_owner: str, repo_name: str, alert_type: str, headline: str, detail_lines: Iterable[str]) -> str:
    detail_html = "".join(f"<li>{line}</li>" for line in detail_lines)
    repo_url = f"{FRONTEND_URL}/repo/{repo_owner}/{repo_name}"
    watchlist_url = f"{FRONTEND_URL}/watchlist"
    return f"""
    <div style=\"font-family: Inter, Arial, sans-serif; color: #e6edf3; background: #0d1117; padding: 24px;\">
      <div style=\"max-width: 640px; margin: 0 auto; background: #161b22; border: 1px solid #30363d; border-radius: 12px; padding: 28px;\">
        <p style=\"margin: 0 0 8px; color: #58a6ff; font-size: 12px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.08em;\">Repodar Watchlist Alert</p>
        <h2 style=\"margin: 0 0 10px; font-size: 24px;\">{repo_owner}/{repo_name}</h2>
        <p style=\"margin: 0 0 18px; color: #8b949e;\">{headline}</p>
        <ul style=\"margin: 0 0 22px; padding-left: 18px; color: #e6edf3;\">{detail_html}</ul>
        <div style=\"display: flex; gap: 12px; flex-wrap: wrap;\">
          <a href=\"{repo_url}\" style=\"background: #58a6ff; color: #0d1117; text-decoration: none; padding: 10px 16px; border-radius: 8px; font-weight: 700;\">Open Repo Radar</a>
          <a href=\"{watchlist_url}\" style=\"border: 1px solid #30363d; color: #e6edf3; text-decoration: none; padding: 10px 16px; border-radius: 8px;\">Manage Watchlist</a>
        </div>
        <p style=\"margin: 18px 0 0; color: #6e7681; font-size: 12px;\">Alert type: {alert_type}</p>
      </div>
    </div>
    """


def build_digest_email(
    frequency: str,
    alerts: list[dict],
    top_breakouts: list[dict],
    unsubscribe_url: Optional[str] = None,
) -> str:
    alert_rows = "".join(
        f"<li><strong>{item['repo']}</strong> — {item['headline']}</li>" for item in alerts
    ) or "<li>No new alerts in this period.</li>"
    breakout_rows = "".join(
        f"<li><strong>{item['repo']}</strong> — Trend {item['trend_score']:.3f}, Sustain {item['sustainability_label']}</li>"
        for item in top_breakouts
    ) or "<li>No scored repos available yet.</li>"
    unsubscribe_html = ""
    if unsubscribe_url:
        unsubscribe_html = f'<p style="margin: 18px 0 0; color: #6e7681; font-size: 12px;"><a href="{unsubscribe_url}" style="color: #8b949e;">Unsubscribe</a></p>'
    return f"""
    <div style=\"font-family: Inter, Arial, sans-serif; color: #e6edf3; background: #0d1117; padding: 24px;\">
      <div style=\"max-width: 720px; margin: 0 auto; background: #161b22; border: 1px solid #30363d; border-radius: 12px; padding: 28px;\">
        <p style=\"margin: 0 0 8px; color: #58a6ff; font-size: 12px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.08em;\">Repodar {frequency.title()} Digest</p>
        <h2 style=\"margin: 0 0 14px; font-size: 24px;\">GitHub AI ecosystem moves worth watching</h2>
        <p style=\"margin: 0 0 22px; color: #8b949e;\">The latest alert activity and top breakouts from Repodar.</p>
        <h3 style=\"margin: 0 0 10px; font-size: 16px;\">Alerts</h3>
        <ul style=\"margin: 0 0 24px; padding-left: 18px;\">{alert_rows}</ul>
        <h3 style=\"margin: 0 0 10px; font-size: 16px;\">Top Breakouts</h3>
        <ul style=\"margin: 0; padding-left: 18px;\">{breakout_rows}</ul>
        {unsubscribe_html}
      </div>
    </div>
    """