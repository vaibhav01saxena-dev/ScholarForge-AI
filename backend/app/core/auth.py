from dataclasses import dataclass
import httpx
import jwt
from fastapi import Depends, HTTPException, Request, status

from app.core.config import settings


@dataclass(frozen=True)
class AuthUser:
    id: str
    email: str = ""
    is_dev_bypass: bool = False


def _is_dev_bypass_allowed() -> bool:
    return settings.app_env.strip().lower() == "development" and settings.dev_auth_bypass


async def verify_supabase_token(token: str) -> AuthUser:
    """Verify a Supabase JWT via local secret (HS256) or Supabase Auth /user endpoint."""
    jwt_secret = settings.supabase_jwt_secret.strip()
    demo_secret = settings.demo_jwt_secret.strip()
    supabase_url = settings.supabase_url.strip().rstrip("/")
    active_secret = jwt_secret or demo_secret
    if active_secret:
        try:
            decode_kwargs: dict[str, object] = {
                "algorithms": ["HS256"],
                "audience": "authenticated",
                "options": {"require": ["exp", "sub", "aud"]},
            }
            if jwt_secret and supabase_url:
                decode_kwargs["issuer"] = f"{supabase_url}/auth/v1"
            payload = jwt.decode(
                token,
                active_secret,
                **decode_kwargs,
            )
            sub = str(payload.get("sub") or "").strip()
            if not sub:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Token missing subject claim.",
                )
            return AuthUser(id=sub, email=str(payload.get("email") or ""))
        except jwt.PyJWTError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Invalid or expired authentication token: {exc}",
            ) from exc

    supabase_url = settings.supabase_url.strip().rstrip("/")
    if supabase_url:
        headers = {"Authorization": f"Bearer {token}"}
        if settings.supabase_service_role_key.strip():
            headers["apikey"] = settings.supabase_service_role_key.strip()
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.get(f"{supabase_url}/auth/v1/user", headers=headers)
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Authentication service unreachable: {exc}",
            ) from exc
        if resp.status_code != 200:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired Supabase session.",
            )
        data = resp.json()
        uid = str(data.get("id") or "").strip()
        if not uid:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authenticated user ID missing.",
            )
        return AuthUser(id=uid, email=str(data.get("email") or ""))

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication is required, and Supabase verification is not configured.",
    )


async def get_current_user(request: Request) -> AuthUser:
    """Resolve authenticated user from Authorization Bearer header, or dev bypass in development."""
    auth_header = request.headers.get("Authorization", "").strip()
    bearer_token = ""
    if auth_header.lower().startswith("bearer "):
        bearer_token = auth_header[7:].strip()

    if bearer_token:
        auth_user = await verify_supabase_token(bearer_token)
        if (
            settings.app_env.strip().lower() != "development"
            and settings.invite_only_signup
            and settings.enforce_invite_allowlist
            and request.url.path != "/api/v1/auth/claim-invite"
        ):
            from app.db.database import get_db

            with get_db() as conn:
                row = conn.execute(
                    "SELECT user_id FROM approved_users WHERE user_id = ?",
                    (auth_user.id,),
                ).fetchone()
            if not row:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Beta invite verification required before accessing this workspace.",
                )
        return auth_user

    if _is_dev_bypass_allowed():
        dev_uid = request.headers.get("X-Dev-User", "").strip() or "dev-local-user"
        return AuthUser(id=dev_uid, email=f"{dev_uid}@local.dev", is_dev_bypass=True)

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required. Provide a valid Bearer token.",
    )
