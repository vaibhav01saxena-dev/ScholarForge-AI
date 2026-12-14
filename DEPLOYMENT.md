# ScholarForge AI — Private Beta Deployment Guide

> **R1 safety hold** — This guide describes infrastructure options. Keep public access suspended until separately approved. The new frontend and backend must be released together with a single [authentication profile](README.md#authentication-profiles-on-the-reliability-branch). The existing Compose file forwards Supabase settings only. Never enable development bypass behind a proxy. Preserve shared historical records separately and do not assign them to new demo visitors.

## Architecture & Persistent Storage
- **Frontend**: Next.js standalone server on port `3000`.
- **Backend**: FastAPI + Uvicorn + headless Playwright Chromium on port `8001`.
- **Persistent Data (`/app/data`)**:
  - `scholarforge.db` (SQLite database with user isolation, drafts, citations, and usage quotas)
  - `uploads/` (isolated reference PDFs, screenshots, supporting files)
  - `exports/` (temporary/generated export artifacts)
  - Always mount a persistent Docker volume (`scholarforge_data:/app/data`) or host directory so data survives container restarts.

## Recommended Low-Cost Private Beta Setup
- **Single VPS (2 vCPU, 4 GB RAM, 40 GB SSD)** running Docker Compose behind a TLS reverse proxy (Caddy or Nginx).
- **Supabase Free/Pro Project** for Auth (Email/Password with Invite-Only code gating).
- Ensure `APP_ENV=production`, `DEV_AUTH_BYPASS=false`, `CORS_ORIGINS=https://your-domain.example`, and `NEXT_PUBLIC_API_URL=https://api.your-domain.example` in production `.env` so JWT authentication and TLS origins are strictly enforced.

## Backup & Restore Procedures
- **Backup** (run via cron or before upgrades; uses SQLite online backup + tar):
  ```bash
  docker compose exec -T backend python -c "import sqlite3; src=sqlite3.connect('/app/data/scholarforge.db'); dst=sqlite3.connect('/app/data/scholarforge.db.bak'); src.backup(dst); dst.close(); src.close()"
  docker run --rm -v scholarforge_data:/data -v $(pwd)/backups:/backup alpine tar czf /backup/scholarforge-$(date +%F).tar.gz -C /data scholarforge.db.bak uploads
  ```
- **Restore**:
  ```bash
  docker compose stop backend
  docker run --rm -v scholarforge_data:/data -v $(pwd)/backups:/backup alpine sh -c "tar xzf /backup/scholarforge-YYYY-MM-DD.tar.gz -C /data && mv /data/scholarforge.db.bak /data/scholarforge.db"
  docker compose start backend
  ```

## Database Migration Note
- Current SQLite storage handles single-instance private beta workloads cleanly.
- Scaling beyond one backend replica or moving to multi-region requires migrating SQLite queries in `backend/app/db/database.py` to PostgreSQL (Supabase DB) and local `uploads/` to Supabase Storage.
