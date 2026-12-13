from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
import hmac
import time

from fastapi import APIRouter, Depends, HTTPException, Request, status
import jwt
from pydantic import BaseModel, Field

from app.core.auth import AuthUser, get_current_user
from app.core.config import settings
from app.services.usage_limits import (
    get_user_usage_summary,
    validate_and_consume_invite,
)

router = APIRouter(tags=["auth-usage"])


class InviteCheckRequest(BaseModel):
    code: str = Field(default="", max_length=100)
    consume: bool = False


class DemoSessionRequest(BaseModel):
    passcode: str = Field(default="", max_length=128)


@router.get("/auth/config")
def get_auth_config() -> dict[str, object]:
    """Public auth readiness metadata (never exposes secrets)."""
    return {
        "supabase_configured": bool(
            settings.supabase_url.strip()
            and (settings.supabase_jwt_secret.strip() or settings.supabase_service_role_key.strip())
        ),
        "dev_bypass_active": (
            settings.app_env.strip().lower() == "development" and settings.dev_auth_bypass
        ),
        "invite_only": settings.invite_only_signup,
        "demo_access_enabled": bool(
            settings.demo_access_code.strip() and settings.demo_jwt_secret.strip()
        ),
    }


_DEMO_ATTEMPTS: dict[str, deque[float]] = defaultdict(deque)
_DEMO_WINDOW_S = 60.0
_DEMO_MAX_ATTEMPTS = 10


@router.post("/auth/demo-session")
def create_demo_session(payload: DemoSessionRequest, request: Request) -> dict[str, str]:
    """Issue a short-lived HS256 JWT when a valid DEMO_ACCESS_CODE is provided."""
    xff = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    client_ip = xff or (request.client.host if request.client else "unknown")
    now_m = time.monotonic()
    bucket = _DEMO_ATTEMPTS[client_ip]
    while bucket and bucket[0] < now_m - _DEMO_WINDOW_S:
        bucket.popleft()
    if len(bucket) >= _DEMO_MAX_ATTEMPTS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many passcode attempts. Please wait a minute and try again.",
        )
    bucket.append(now_m)

    expected = settings.demo_access_code.strip()
    secret = settings.demo_jwt_secret.strip()
    if not expected or not secret:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demo passcode access is not enabled on this server.",
        )
    if not hmac.compare_digest(payload.passcode.strip(), expected):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid demo access passcode.",
        )
    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {
            "sub": "demo-reviewer",
            "email": "demo@scholarforge.local",
            "aud": "authenticated",
            "iat": now,
            "exp": now + timedelta(hours=4),
        },
        secret,
        algorithm="HS256",
    )
    return {"access_token": token, "token_type": "bearer"}


@router.get("/auth/me")
def get_me(user: AuthUser = Depends(get_current_user)) -> dict[str, object]:
    return {
        "id": user.id,
        "email": user.email,
        "is_dev_bypass": user.is_dev_bypass,
    }


@router.post("/auth/validate-invite")
def validate_invite(payload: InviteCheckRequest) -> dict[str, bool]:
    valid = validate_and_consume_invite(payload.code, consume=payload.consume)
    if not valid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or exhausted beta invite code.",
        )
    return {"valid": True}


@router.post("/auth/claim-invite")
def claim_invite(
    payload: InviteCheckRequest,
    user: AuthUser = Depends(get_current_user),
) -> dict[str, bool]:
    """Bind a valid beta invite code to an authenticated Supabase user ID."""
    from datetime import datetime, timezone
    from app.db.database import get_db

    valid = validate_and_consume_invite(payload.code, consume=True)
    if not valid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or exhausted beta invite code.",
        )
    with get_db() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO approved_users (user_id, email, invite_code, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (
                user.id,
                user.email,
                payload.code.strip(),
                datetime.now(timezone.utc).isoformat(),
            ),
        )
    return {"approved": True}


@router.get("/usage")
def get_usage(user: AuthUser = Depends(get_current_user)) -> dict[str, int]:
    return get_user_usage_summary(user.id)
