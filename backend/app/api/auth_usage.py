import hashlib
import secrets
import hmac
import time

from fastapi import APIRouter, Depends, HTTPException, Request, status
import jwt
from pydantic import BaseModel, Field

from app.core.auth import AuthUser, DEMO_AUDIENCE, DEMO_ISSUER, auth_mode_for, get_current_user
from app.core.rate_limit import (
    client_identity,
    demo_attempts as _DEMO_ATTEMPTS,  # shared test reset handle
    guest_session_daily as _GUEST_DAILY,
)
from app.db.database import get_db
from app.core.config import settings
from app.services.usage_limits import (
    get_user_usage_summary,
    claim_membership,
    invite_available,
)

router = APIRouter(tags=["auth-usage"])


class InviteCheckRequest(BaseModel):
    code: str = Field(default="", max_length=100)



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
        "invite_only": settings.invite_required,
        "demo_access_enabled": mode == "demo",
        "guest_access_enabled": mode == "demo" and settings.hosted_demo_mode,
    }


@router.post("/auth/demo-session")
def create_demo_session(payload: DemoSessionRequest, request: Request) -> dict[str, str]:
    """Issue a short-lived HS256 JWT for an isolated demo/guest session."""
    expected = settings.demo_access_code.strip()
    secret = settings.demo_jwt_secret.strip()
    if auth_mode_for(request) != "demo":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demo passcode access is not enabled on this server.",
        )
    if not settings.hosted_demo_mode:
        if not hmac.compare_digest(payload.passcode.strip().encode(), expected.encode()):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Invalid demo access passcode.",
            )
    elif not payload.resume_token:
        wait = _GUEST_DAILY.take(client_identity(request))
        if wait:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Daily guest session limit reached for this network. Try again later.",
                headers={"Retry-After": str(wait)},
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
    if not settings.invite_required or not invite_available(payload.code):
        raise HTTPException(403, "Invitation unavailable.")
    return {"valid": True}


@router.post("/auth/claim-invite")
def claim_invite(
    payload: InviteCheckRequest,
    user: AuthUser = Depends(get_current_user),
) -> dict[str, bool]:
    if not settings.invite_required:
        raise HTTPException(403, "Invitations are not enabled.")
    claim_membership(user.id, user.email, payload.code)
    return {"approved": True}


@router.get("/usage")
def get_usage(user: AuthUser = Depends(get_current_user)) -> dict[str, int]:
    return get_user_usage_summary(user.id)
