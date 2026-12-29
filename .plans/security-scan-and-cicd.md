# ExecPlan: Security Alert Remediation, Advanced Code Scanning & CI/CD Pipeline

## Goal
Resolve the 3 genuinely affected/stale GitHub Dependabot alert packages (`aiohttp`, `python-multipart`, `es-toolkit`), remove the secret-leaking debug workflow, and establish a hardened GitHub Actions pipeline covering SAST (CodeQL + Bandit), secret scanning (Gitleaks), dependency/SBOM auditing (`pip-audit`, `npm audit`, Trivy, Dependency Review), CI verification (`pytest`, `eslint`, `tsc`, `next build`), and gated production deployment to the OCI backend + Vercel frontend.

## Verified Context
- `backend/requirements.txt`: Pins `python-multipart==0.0.30` (L5) and `aiohttp==3.14.4` (L14) since commit `a3492f8`. GitHub's Dependency Graph is stale (`= 0.0.22` and `= 3.13.3`), keeping 41 `aiohttp` alerts and 5 of 6 `python-multipart` alerts open. Only `#75 GHSA-v9pg-7xvm-68hf` (Low, `< 0.0.31`) remains unpatched at `0.0.30`.
- `frontend/package.json`: Next.js `^16.4.1`, React `19.2.3`, `recharts` `^3.8.1`, with existing `overrides` block (L34-46) and scripts `lint` (`eslint`) and `build` (`next build`).
- `frontend/package-lock.json`: `node_modules/es-toolkit` is locked at `1.47.0` (L4347-4351), pulled transitively by `recharts@3.8.1`. Alert `#177 GHSA-mc5p-3gj7-h877` (High) is patched in `1.53.1`.
- `.github/workflows/debug_url.yml`: Manual workflow that base64-encodes and prints `secrets.RENDER_BACKEND_URL` to Actions logs (must be deleted).
- `.github/workflows/sync.yml`: Scheduled ingestion/scoring pipeline triggering `POST /admin/run-all` and polling `GET /admin/pipeline-status` using `secrets.OCI_BACKEND_URL` (fallback `secrets.RENDER_BACKEND_URL`) and `secrets.REPODAR_ADMIN_API_KEY`.
- `backend/app/main.py`: Exposes `GET /health` via `health(db: Session = Depends(get_db))` (L643-644).
- `backend/Procfile`: Runs `release: python -m alembic upgrade head` and `web: python -m uvicorn app.main:app --host 127.0.0.1 --port ${PORT:-8000} --workers 1 --proxy-headers --forwarded-allow-ips="${FORWARDED_ALLOW_IPS:-127.0.0.1}"`.
- `backend/tests/conftest.py`: Overrides `DATABASE_URL` to `sqlite:///:memory:` before importing `app.database.Base`; pytest runs without Postgres. Contains 27 `test_*.py` modules.
- `OCI_DEPLOY_CHECKLIST.md`: Documents OCI VM backend (Uvicorn on `127.0.0.1:8000` behind Nginx/Caddy) + Vercel frontend + GitHub Actions secrets (`OCI_BACKEND_URL`, `REPODAR_ADMIN_API_KEY`).
- GitHub repo `saikumargudelly/repodar` is **public** (`default_branch: main`):
  - `secret_scanning`: enabled, `secret_scanning_push_protection`: enabled
  - `dependabot_security_updates`: disabled
  - Code Scanning: no analysis found (`404`)
- Local toolchain observed: `Python 3.14.3`, `Node v22.23.3`, `npm 10.9.9`.

## Constraints
- **Libraries & APIs:**
  - Use free, GitHub-native / open-source actions only (CodeQL, Dependency Review, Gitleaks, Trivy, `pip-audit`, `ruff`, `bandit`).
  - Pin all third-party GitHub Actions to full commit SHAs or verified major tags with minimal `permissions:` blocks (least privilege: default `contents: read`).
  - No new runtime app dependencies beyond bumping `python-multipart==0.0.31` and overriding `es-toolkit>=1.53.1`.
- **Budgets:**
  - CI checks should run backend and frontend jobs in parallel with pip/npm caching.
  - Scheduled security scans run weekly on cron (`main` pushes and PRs run on demand).
- **Non-Goals:**
  - Do not modify application business logic, database schema, or frontend UI components.
  - Do not alter `.github/workflows/sync.yml` behavior (only leave it intact and untouched unless secrets are renamed).
  - Do not commit real secrets, SSH keys, or `.env` files to the repository.
  - Do not auto-merge Dependabot PRs without passing CI + security gates.

## Vertical Slices
- [x] **Slice 1: Remediate Open Alerts & Remove Secret-Leak Workflow** — Scope: `backend/requirements.txt`, `frontend/package.json`, `frontend/package-lock.json`, delete `.github/workflows/debug_url.yml` | Verify: `cd frontend && npm ls es-toolkit && npm audit --audit-level=high` and `grep -E "^(python-multipart|aiohttp)==" backend/requirements.txt`
  - Bump `python-multipart==0.0.30` → `0.0.31` in `backend/requirements.txt`.
  - Add `"es-toolkit": ">=1.53.1"` to `overrides` in `frontend/package.json` and regenerate `frontend/package-lock.json`.
  - Delete `.github/workflows/debug_url.yml`.
- [x] **Slice 2: Dependabot Configuration & Repo Security Settings** — Scope: `.github/dependabot.yml` (+ manual/CLI repo setting enablement) | Verify: `yamllint .github/dependabot.yml` or Python `yaml.safe_load` check + `gh api repos/saikumargudelly/repodar -q '.security_and_analysis'`
  - Configure weekly grouped updates for `pip` (`/backend`), `npm` (`/frontend`), and `github-actions` (`/`).
  - Enable `dependabot_security_updates` on `saikumargudelly/repodar` (via `gh api -X PUT .../automated-security-fixes` or repo Settings UI).
  - Submit/refresh GitHub Dependency Graph snapshot via pushing Slice 1 (or `dependency-submission` job in Slice 3) so the 47 stale `aiohttp`/`python-multipart` alerts auto-close.
- [x] **Slice 3: Security Scanning Workflow (SAST, Secrets, Vulns, SBOM)** — Scope: `.github/workflows/security.yml` | Verify: YAML syntax check + `actionlint` (if installed) + workflow run on push/PR
  - **CodeQL** (`python` + `javascript-typescript`, `security-and-quality` suite, SARIF upload to Security tab).
  - **Dependency Review** on PRs (fail on `high`/`critical`, block denied licenses if desired).
  - **Gitleaks** secret scan (full git history on schedule/`main`, diff on PRs).
  - **Backend audit & SAST:** `pip-audit -r backend/requirements.txt` + `bandit -r backend/app -ll` (report or fail on high/medium).
  - **Frontend audit:** `npm audit --audit-level=high` inside `frontend/`.
  - **Trivy filesystem scan:** scan repo for HIGH/CRITICAL vulns and misconfigurations, upload SARIF to GitHub Security tab.
- [x] **Slice 4: CI Quality & Build Gate Workflow** — Scope: `.github/workflows/ci.yml` | Verify: local `pytest`, `ruff`, `npm run lint`, `npx tsc --noEmit`, `npm run build`
  - **Backend job:** install `backend/requirements.txt` + dev tools (`ruff`, `pytest`), run `ruff check backend/app` (non-blocking or scoped to avoid unrelated backlog), and `cd backend && pytest -q`.
  - **Frontend job:** `npm ci`, `npm run lint`, `npx tsc --noEmit`, `npm run build`.
  - Concurrency cancellation for superseded PR runs.
- [x] **Slice 5: Gated Deployment Pipeline (OCI Backend + Vercel Frontend)** — Scope: `.github/workflows/deploy.yml` | Verify: YAML syntax check + dry-run/docs for required GitHub Environment secrets
  - Uses GitHub `production` environment (supports required reviewers & environment-scoped secrets).
  - Triggers only on `workflow_run` success of CI + Security on `main` (or manual `workflow_dispatch`).
  - **Backend deploy job (OCI):** SSH deploy using `OCI_HOST`, `OCI_USER`, `OCI_SSH_KEY`, `OCI_APP_DIR` — pulls latest `main`, installs `requirements.txt`, runs `alembic upgrade head`, restarts backend service (systemd or Docker Compose, pending user confirmation), and verifies `GET /health` returns HTTP `200` (fails loudly if unhealthy).
  - **Frontend deploy job (Vercel):** optional explicit smoke check against `NEXT_PUBLIC_SITE_URL` / `VERCEL_DEPLOY_HOOK` (or rely on Vercel Git integration).
- [ ] **Slice 6: Branch Protection Ruleset & End-to-End Verification** — Scope: GitHub repo settings (`main` branch protection / ruleset) | Verify: `gh api repos/saikumargudelly/repodar/dependabot/alerts?state=open` shows `0` alerts; Security tab shows CodeQL + Trivy SARIF; `main` requires CI + Security status checks.

## Done-When Verification Commands
```sh
# 1. Alert remediation checks
grep -E "^(python-multipart|aiohttp)==" backend/requirements.txt
cd frontend && npm ls es-toolkit && npm audit --audit-level=high

# 2. Local CI parity checks
cd frontend && npm run lint && npx tsc --noEmit && npm run build
cd backend && pytest -q

# 3. Workflow YAML validation
python3 -c "import glob, yaml; [yaml.safe_load(open(f)) for f in glob.glob('.github/**/*.yml', recursive=True)]; print('All YAML valid')"

# 4. Post-push GitHub verification
gh api repos/saikumargudelly/repodar/dependabot/alerts?state=open -q 'length'
gh api repos/saikumargudelly/repodar/code-scanning/alerts -q 'length'
```

## Confirmed Decisions
1. **OCI deployment mechanism:** `systemd` (`sudo systemctl restart repodar`, configurable via secret/env with `repodar` default).
2. **Enforcement mode:** Blocking — `pip-audit`, `bandit`, `trivy`, and `ruff` fail on high/critical findings.
3. **Frontend deployment:** Keep Vercel's native Git integration (default); GitHub Actions runs smoke checks only.
