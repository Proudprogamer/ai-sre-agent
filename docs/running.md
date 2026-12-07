# Running locally

1. `docker compose up -d` (postgres)
2. Create a fresh database and its schema (put `DATABASE_URL=postgresql://aisre:aisre@localhost:5432/aisre_live` in the repo-root `.env` first):
   ```
   docker exec aisre-postgres-1 createdb -U aisre aisre_live
   cd platform && python -c "from aisre import db; c=db.connect(); db.init_schema(c)"
   ```
3. In three terminals:
   ```
   cd platform && python -m aisre.api        # from platform/ (or with it on PYTHONPATH)
   cd platform && python -m aisre.worker     # from platform/
   npm --prefix dashboard run dev            # from the repo root
   ```
   Raise an incident from the command line (from `platform/`): `python -m aisre.api raise "checkout returns 500"` (optional `--service`, `--detected-at`).
   Both Python entry points load the repo-root `.env` first; variables already in the environment win.
   The worker stops at start-up and names any missing `AISRE_*` fix-loop setting.

## Variables

Secrets: `RENDER_API_KEY`, `GITHUB_TOKEN`, `CLAUDE_CODE_OAUTH_TOKEN`, `AISRE_MASK_KEY` (optional).

Config, required by the worker: `DATABASE_URL`, `AISRE_RENDER_SERVICE_ID`, `AISRE_GITHUB_REPO`, `AISRE_REPO_CLONE`, `AISRE_IMPORT_MODULE`, `AISRE_BASE_COMMIT`.

Config, optional: `AISRE_ORG` (default demo-org), `AISRE_SERVICE` (default test-app), `AISRE_MODEL`, `AISRE_TOKEN_CAP`, `AISRE_CALL_LOG`.
