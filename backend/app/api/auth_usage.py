from collections import defaultdict, deque
import hashlib
import secrets
import hmac
import time

from fastapi import APIRouter, Depends, HTTPException, Request, status
import jwt
from pydantic import BaseModel, Field

from app.core.auth import AuthUser, DEMO_AUDIENCE, DEMO_ISSUER, auth_mode_for, get_current_user
from app.db.database import get_db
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
    resume_token: str | None = Field(default=None, min_length=1, max_length=128)


@router.get("/auth/config")
def get_auth_config(request: Request) -> dict[str, object]:
    mode = auth_mode_for(request)
    return {
        "mode": mode,
        "supabase_configured": mode == "supabase",
        "dev_bypass_active": mode == "local",
        "invite_only": settings.invite_only_signup,
        "demo_access_enabled": mode == "demo",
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
    if auth_mode_for(request) != "demo":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demo passcode access is not enabled on this server.",
        )
    if not hmac.compare_digest(payload.passcode.strip().encode(), expected.encode()):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid demo access passcode.",
        )
    now = int(time.time())
    # The tab must prove possession AND supply the passcode to resume.
    resume = payload.resume_token or secrets.token_urlsafe(32)
    digest = hashlib.sha256(resume.encode()).hexdigest()
    with get_db() as conn:
        conn.execute("DELETE FROM demo_sessions WHERE expires_at <= ?", (now,))
        if payload.resume_token:
            row = conn.execute(
                "SELECT user_id, expires_at FROM demo_sessions WHERE resume_hash = ?", (digest,)
            ).fetchone()
            if not row:
                raise HTTPException(401, "This temporary workspace is no longer available.")
            uid, deadline = row["user_id"], row["expires_at"]
        else:
            uid, deadline = "demo-" + secrets.token_hex(16), now + 86400
            conn.execute(
                "INSERT INTO demo_sessions(user_id, resume_hash, expires_at) VALUES (?, ?, ?)",
                (uid, digest, deadline),
            )
    token = jwt.encode(
        {"iss": DEMO_ISSUER, "sub": uid, "aud": DEMO_AUDIENCE, "iat": now,
         "exp": min(now + 4 * 3600, deadline), "jti": secrets.token_hex(16)},
        secret,
        algorithm="HS256",
    )
    return {"access_token": token, "token_type": "bearer", "resume_token": resume}


@router.post("/auth/demo-logout", status_code=204)
def end_demo_session(user: AuthUser = Depends(get_current_user)) -> None:
    if settings.auth_mode != "demo":
        raise HTTPException(403, "Demo access is disabled.")
    with get_db() as conn:
        conn.execute("DELETE FROM demo_sessions WHERE user_id = ?", (user.id,))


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
