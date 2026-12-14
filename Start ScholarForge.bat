@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

set "PORT=8002"
set "APP_URL=http://127.0.0.1:%PORT%"
set "VENV_PY=%~dp0backend\.venv\Scripts\python.exe"
set "STATIC_DIR=%~dp0frontend\out"
set "BACKEND_ENV=%~dp0backend\.env"

echo === ScholarForge AI Local Launcher ===

if not exist "%VENV_PY%" (
    echo [ERROR] Python virtual environment not found at "%VENV_PY%".
    echo Run: python -m venv backend\.venv ^&^& backend\.venv\Scripts\pip install -r backend\requirements.txt
    pause
    exit /b 1
)

REM 1. Check if ScholarForge is already running on port %PORT%
powershell -NoProfile -Command "try { $r = Invoke-RestMethod -Uri '%APP_URL%/api/v1/status' -TimeoutSec 2; if ($r.platform -eq 'ScholarForge AI') { exit 0 } else { exit 2 } } catch { exit 1 }"
if %ERRORLEVEL% EQU 0 (
    echo ScholarForge AI is already running at %APP_URL%. Opening browser...
    start "" "%APP_URL%"
    exit /b 0
)

REM 2. Check if port %PORT% is occupied by an unrelated application
powershell -NoProfile -Command "$c = Get-NetTCPConnection -LocalPort %PORT% -State Listen -ErrorAction SilentlyContinue; if ($c) { exit 1 } else { exit 0 }"
if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] Port %PORT% is already in use by another application.
    echo Stop the other service or configure a different port before starting ScholarForge AI.
    pause
    exit /b 1
)

REM 3. Build static frontend once if frontend\out\index.html is missing
if not exist "%STATIC_DIR%\index.html" (
    echo Static frontend build not found. Building frontend\out...
    where npm.cmd >nul 2>&1
    if errorlevel 1 (
        echo [ERROR] npm.cmd not found. Install Node.js 20+ to build the frontend.
        pause
        exit /b 1
    )
    pushd "%~dp0frontend"
    if not exist "node_modules" call npm.cmd ci
    set "SF_STATIC_EXPORT=1"
    set "NEXT_PUBLIC_API_URL=/"
    call npm.cmd run build
    if errorlevel 1 (
        popd
        echo [ERROR] Static frontend build failed.
        pause
        exit /b 1
    )
    popd
)

REM 4. Create default local .env ONLY if missing (never overwrite existing user credentials)
if not exist "%BACKEND_ENV%" (
    echo Creating local development backend\.env ^(preserving all future edits^)...
    (
        echo APP_ENV=development
        echo DEV_AUTH_BYPASS=true
        echo HOSTED_DEMO_MODE=false
        echo CORS_ORIGINS=http://127.0.0.1:%PORT%,http://localhost:%PORT%
        echo AI_PROVIDER=gemini
        echo GEMINI_MODEL=gemini-3.5-flash-lite
    ) > "%BACKEND_ENV%"
)

REM 5. Start FastAPI serving the static frontend and persistent local data
echo Starting ScholarForge AI on %APP_URL%...
start "ScholarForge AI Server" /D "%~dp0backend" cmd /c set "SERVE_STATIC_DIR=%STATIC_DIR%" ^&^& "%VENV_PY%" -m uvicorn app.main:app --host 127.0.0.1 --port %PORT%

REM 6. Wait for readiness
powershell -NoProfile -Command "$deadline = (Get-Date).AddSeconds(25); while ((Get-Date) -lt $deadline) { try { $r = Invoke-RestMethod -Uri '%APP_URL%/api/v1/status' -TimeoutSec 2; if ($r.ready -eq $true) { exit 0 } } catch {}; Start-Sleep -Milliseconds 500 }; exit 1"
if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] ScholarForge AI did not report ready within 25 seconds. Check the server window for details.
    pause
    exit /b 1
)

echo ScholarForge AI is ready at %APP_URL%.
start "" "%APP_URL%"
exit /b 0
