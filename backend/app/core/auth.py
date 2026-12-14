from dataclasses import dataclass
from ipaddress import ip_address
import re
import time

import httpx
import jwt
from fastapi import HTTPException, Request

from app.core.config import settings
from app.db.database import get_db

DEMO_ISSUER = "scholarforge-demo"
DEMO_AUDIENCE = "scholarforge-workspace"


@dataclass(frozen=True)
class AuthUser:
    id: str
    email: str = ""
    is_dev_bypass: bool = False


def rejected() -> HTTPException:
    return HTTPException(401, "Please sign in again.", headers={"WWW-Authenticate": "Bearer"})


def auth_mode_for(request: Request) -> str:
    mode = settings.auth_mode
    if mode == "local":
        try:
            loopback = request.client and ip_address(request.client.host).is_loopback
        except ValueError:
            loopback = False
        if (not loopback or request.url.hostname not in {"localhost", "127.0.0.1", "::1"}
                or any(k in request.headers for k in ("forwarded", "x-forwarded-for", "x-forwarded-host"))):
            raise HTTPException(403, "Local access requires a direct loopback connection.")
    return mode


def _subject(payload: dict) -> AuthUser:
    uid = payload.get("sub")
    if (not isinstance(uid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", uid)
            or uid == "dev-local-user" or uid.startswith("demo-")):
        raise rejected()
    return AuthUser(id=uid, email=str(payload.get("email") or ""))


async def _remote_user(token: str) -> AuthUser:
    url = settings.supabase_url.strip().rstrip("/")
    headers = {"Authorization": f"Bearer {token}", "apikey": settings.supabase_service_role_key.strip()}
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            response = await client.get(f"{url}/auth/v1/user", headers=headers)
        if response.status_code in (401, 403):
            raise rejected()
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(503, "Sign-in is temporarily unavailable.") from None
    return _subject({"sub": data.get("id"), "email": data.get("email")})


async def _verify(token: str, mode: str) -> AuthUser:
    demo = mode == "demo"
    if not demo and not settings.supabase_jwt_secret.strip():
        return await _remote_user(token)
    try:
        payload = jwt.decode(
            token,
            (settings.demo_jwt_secret if demo else settings.supabase_jwt_secret).strip(),
            algorithms=["HS256"],
            audience=DEMO_AUDIENCE if demo else "authenticated",
            issuer=DEMO_ISSUER if demo else settings.supabase_url.strip().rstrip("/") + "/auth/v1",
            options={"require": ["sub", "aud", "iss", "exp"] + (["iat"] if demo else [])},
        )
    except (jwt.PyJWTError, TypeError, ValueError, OverflowError):
        raise rejected() from None
    if not demo:
        return _subject(payload)
    uid = payload["sub"]
    if not re.fullmatch(r"demo-[a-f0-9]{32}", uid):
        raise rejected()
    with get_db() as conn:
        active = conn.execute(
            "SELECT 1 FROM demo_sessions WHERE user_id = ? AND expires_at > ?",
            (uid, int(time.time())),
        ).fetchone()
    if not active:
        raise rejected()
    return AuthUser(id=uid)


async def get_current_user(request: Request) -> AuthUser:
    mode = auth_mode_for(request)
    header = request.headers.get("authorization")
    if mode == "local" and header is None:
        return AuthUser("dev-local-user", "dev-local-user@local.dev", True)
    scheme, _, token = (header or "").partition(" ")
    if mode == "local" or scheme.lower() != "bearer" or not token.strip():
        raise rejected()
    user = await _verify(token.strip(), mode)
    if (mode == "supabase" and settings.invite_only_signup and settings.enforce_invite_allowlist
            and request.url.path != "/api/v1/auth/claim-invite"):
        with get_db() as conn:
            row = conn.execute("SELECT 1 FROM approved_users WHERE user_id = ?", (user.id,)).fetchone()
        if not row:
            raise HTTPException(403, "Beta invite verification required before accessing this workspace.")
    return user
