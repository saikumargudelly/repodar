# OCI Production Deployment Checklist

Reference for running Repodar's FastAPI + PostgreSQL backend on an always-on Oracle Cloud Infrastructure (OCI) VM behind a reverse proxy, paired with the Next.js frontend on Vercel.

---

## 1. Backend Process (`uvicorn`)

Bind Uvicorn strictly to loopback so clients cannot bypass the reverse proxy or forge `X-Forwarded-For` / `X-Real-IP` headers:

```bash
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips="127.0.0.1"
```

*(Adjust `--workers` if desired, or keep `--workers 1` when `ENABLE_IN_APP_SCHEDULER=true`.)*

---

## 2. Reverse Proxy Config on OCI

### Option A: Nginx

```nginx
server {
    listen 443 ssl http2;
    server_name api.yourdomain.com;

    # TLS certificates (e.g. Certbot / Let's Encrypt)
    # ssl_certificate /etc/letsencrypt/live/api.yourdomain.com/fullchain.pem;
    # ssl_certificate_key /etc/letsencrypt/live/api.yourdomain.com/privkey.pem;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_buffering off; # Required for SSE streaming (/research/sessions/*/stream)
    }
}
```

### Option B: Caddy

```caddyfile
api.yourdomain.com {
    reverse_proxy 127.0.0.1:8000 {
        header_up X-Real-IP {remote_host}
        flush_interval -1 # Required for SSE streaming
    }
}
```

*(Caddy automatically sets `X-Forwarded-For` and `X-Forwarded-Proto` when proxying over HTTP.)*

---

## 3. OCI Backend `.env` Checklist

| Variable | Required | Notes |
| --- | --- | --- |
| `DATABASE_URL` | Yes | Local OCI PostgreSQL connection string (`postgresql+psycopg2://...`) |
| `CLERK_JWKS_URL` | Yes | `https://<your-clerk-domain>/.well-known/jwks.json` |
| `ADMIN_SECRET_KEY` | Yes | Protects `/admin/*` endpoints (used by the external cron job) |
| `FRONTEND_URL` | Yes | Production frontend URL (e.g. `https://repodar.vercel.app` or custom domain) |
| `GITHUB_TOKEN` | Yes | GitHub PAT for repo ingestion & metrics |
| `TRUSTED_PROXY_IPS` | Yes | Comma-separated proxy IPs (default `127.0.0.1,::1`) |
| `RESEND_API_KEY` | Optional | Resend API key; leave unset until sender domain is verified |
| `RESEND_FROM_EMAIL` | Optional | Verified custom domain sender (e.g. `alerts@yourdomain.com`); digest form stays hidden on landing page until both `RESEND_API_KEY` and a non-`.vercel.app`/`.onrender.com` sender are set |

---

## 4. Vercel Frontend Environment Checklist

| Variable | Required | Example |
| --- | --- | --- |
| `NEXT_PUBLIC_API_URL` | Yes | `https://api.yourdomain.com` |
| `NEXT_PUBLIC_SITE_URL` | Yes | `https://repodar.vercel.app` (or custom domain) |

---

## 5. External Cron Job Configuration

Trigger `POST https://api.yourdomain.com/admin/run-all` on your schedule with header:
- `X-Admin-Key`: matches `ADMIN_SECRET_KEY` on OCI
