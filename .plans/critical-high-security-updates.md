# ExecPlan: Critical & High Security Dependency Updates

## Goal
Resolve all open Critical and High GitHub Dependabot security advisories in `backend/requirements.txt` and `frontend/package.json` / `frontend/package-lock.json` without breaking builds or test suites.

## Verified Context
- `backend/requirements.txt`: pins `aiohttp==3.13.3` (High advisories patched in `3.14.4`) and `python-multipart==0.0.22` (High advisories patched in `0.0.30`).
- `backend/app/routers/research.py`: uses `aiohttp.FormData`, `aiohttp.ClientSession`, and `aiohttp.ClientTimeout`.
- `backend/app/routers/orgs.py`: uses `aiohttp.ClientSession` and `aiohttp.ClientTimeout`.
- `backend/app/routers/widgets.py`: imports `aiohttp`.
- `backend/tests/`: pytest suite runnable via `backend/.venv/bin/pytest`.
- `frontend/package.json`: specifies `"next": "^16.3.2"` (Critical & High advisories patched in `16.4.1`), `"eslint-config-next": "^16.3.2"`, and `"overrides"` including `"sharp": ">=0.35.0"`.
- `frontend/package-lock.json`: transitive High advisories in `browserslist` (patched `4.28.7`), `cross-spawn` (patched `7.1.1`), `dompurify` (patched `3.5.0`), `js-yaml` (patched `4.3.2`), `sharp` (patched `0.35.5`), and `source-map-js` (patched `1.2.2`).
- `frontend/next.config.ts` & `frontend/eslint.config.mjs`: Next.js and ESLint configs; scripts `npm run lint` and `npm run build` in `frontend/package.json`.

## Constraints
- **Libraries & APIs:** Only bump existing dependencies and `frontend/package.json` `overrides` to the minimum patched versions (or latest compatible minor/patch) required by the Critical/High advisories; do not introduce new packages or unrelated refactors.
- **Budgets:** Keep lockfile diffs minimal and avoid major-version upgrades outside Next.js `16.x` / patched transitive ranges.
- **Non-Goals:**
  - Medium/Low Dependabot advisories (unless resolved incidentally as transitive dependencies of `next`).
  - Remote Ubuntu OS `apt` updates on `repodar-backend` (45 `apt` updates + 4 ESM Apps updates cannot be executed from this local macOS workspace; must be run directly on `repodar-backend`).
  - Cerebras `404` startup warning and DB `[POOL WARNING]` in `backend/app/utils/llm_providers.py` and `backend/app/database.py` (separate from dependency updates).

## Vertical Slices
- [x] **Slice 1:** Update `aiohttp==3.14.4` and `python-multipart==0.0.30` in `backend/requirements.txt`, install into `backend/.venv`, and verify dependency consistency and tests — Scope: `backend/requirements.txt` | Verify: `cd backend && uv pip install --python .venv/bin/python -r requirements.txt && uv pip check --python .venv/bin/python && .venv/bin/pytest`
- [x] **Slice 2:** Update `next` and `eslint-config-next` to `^16.4.1` and add/update `overrides` in `frontend/package.json` (`"browserslist": ">=4.28.7"`, `"cross-spawn": ">=7.1.1"`, `"dompurify": ">=3.5.0"`, `"js-yaml": ">=4.3.2"`, `"sharp": ">=0.35.5"`, `"source-map-js": ">=1.2.2"`) so `package-lock.json` resolves patched versions, then verify lint and production build — Scope: `frontend/package.json`, `frontend/package-lock.json` | Verify: `cd frontend && npm install && npm run lint && npm run build`

## Done-When Verification Commands
```sh
cd backend && uv pip check --python .venv/bin/python && .venv/bin/pytest
cd frontend && npm run lint && npm run build
cd frontend && npm audit --audit-level=high
```
