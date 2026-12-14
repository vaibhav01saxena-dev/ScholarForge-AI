# ScholarForge AI Deployment, Persistence & Recovery Guide

## 1. Deployment Profiles

### Profile A: Persistent Local Authoring (Windows One-Click)
- **Launcher**: Double-click `Start ScholarForge.bat` (and `Stop ScholarForge.bat` to stop).
- **Architecture**: FastAPI (`127.0.0.1:8002`) serves both `/api/v1/*` and the statically exported frontend (`frontend/out`) in a single process.
- **Persistence**: Durable local SQLite (`backend/data/scholarforge.db`) and uploaded files (`backend/data/uploads/`).
- **Auth**: Loopback-only `APP_ENV=development` + `DEV_AUTH_BYPASS=true` (blocked on non-loopback or production).

### Profile B: Recommended Render Free Public Demo (₹0/month)
Defined in `render.yaml`:
1. **`scholarforge-web` (Render Static Site — Free)**:
   - Build command: `cd frontend && npm ci && SF_STATIC_EXPORT=1 npm run build`
   - Publish directory: `./frontend/out`
   - Env: `NEXT_PUBLIC_API_URL=https://<your-api>.onrender.com`
   - Automatic wake-up: `frontend/src/lib/connection.ts` probes `/api/v1/status` with bounded backoff (up to ~105s) on load, showing a themed startup message and manual retry if exhausted.
2. **`scholarforge-api` (Render Docker Web Service — Free, 512 MB RAM / 0.1 CPU)**:
   - Dockerfile: `./backend/Dockerfile`
   - Health check: `/api/v1/status`
   - Env: `APP_ENV=production`, `DEV_AUTH_BYPASS=false`, `HOSTED_DEMO_MODE=true`, `ALLOW_WEBSITE_CAPTURE=false`, `CORS_ORIGINS=https://<your-web>.onrender.com`, `DEMO_ACCESS_CODE`, `DEMO_JWT_SECRET` (>= 32 bytes), `GEMINI_API_KEY`.
   - **Ephemeral Storage Notice**: Render Free instances have no durable mounted disk. Saved projects, drafts, and uploads are lost on service spin-down, restart, or redeploy. Do not upload confidential academic manuscripts to the public demo; download PDF/DOCX/LaTeX outputs before leaving.

### Profile C: Fallback Single-Origin Render Web Service
- Build `frontend/out` (`SF_STATIC_EXPORT=1 NEXT_PUBLIC_API_URL=/ npm run build`) into the backend image and set `SERVE_STATIC_DIR=/app/static`.
- Trade-off: Cold starts block the initial HTML page load until the container finishes booting, whereas Profile B loads the static UI immediately and displays the wake-up progress screen.

---

## 2. Backup & Restoration (`OPS-05`)

### Local Data Directory (`backend/data`)
Use `backend/scripts/backup_restore.py` (uses `sqlite3.Connection.backup()` for consistent snapshots and verifies SHA-256 hashes of the DB and all uploads without copying `.env` secrets):

```powershell
# Create verified backup
backend\.venv\Scripts\python.exe backend\scripts\backup_restore.py backup --data-dir backend\data --out D:\ScholarForge-Backups\2026-12-14

# Verify backup integrity
backend\.venv\Scripts\python.exe backend\scripts\backup_restore.py verify --backup-dir D:\ScholarForge-Backups\2026-12-14

# Restore to a clean directory (add --force only when intentionally replacing an existing DB)
backend\.venv\Scripts\python.exe backend\scripts\backup_restore.py restore --backup-dir D:\ScholarForge-Backups\2026-12-14 --target-dir backend\data_restored
```

### Docker Compose Named Volume
Compose prefixes unnamed/named volumes with the project name (e.g., `<project>_scholarforge_data` mounted at `/app/data`). Always inspect the actual resolved volume name first:

```powershell
docker compose ps
docker volume ls --filter "name=scholarforge_data"
# Copy consistent backup out of running backend container
docker compose exec backend python scripts/backup_restore.py backup --data-dir /app/data --out /tmp/sf_backup
docker compose cp backend:/tmp/sf_backup ./sf_backup_local
```

---

## 3. Reproducible Setup & Verification (`OPS-07`)
- **Python**: `3.12+` (tested on `3.14.7`) — `python -m venv backend\.venv` then `backend\.venv\Scripts\pip install -r backend\requirements.txt` and `playwright install chromium`.
- **Node.js**: `20+` (tested on `24.19.0`) — `cd frontend && npm ci`.
- **Tests**:
  - Backend: `cd backend && .\.venv\Scripts\python.exe -m pytest tests -q`
  - Chromium behavioral: `cd backend && .\.venv\Scripts\python.exe -m pytest browser -q` (with `SF_BROWSER_BUILD` pointing to `frontend`)
  - Frontend: `cd frontend && npx tsc --noEmit && npx eslint --no-cache src && npm run build`
