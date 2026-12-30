"""
Authentication endpoints — login with the password, returns a JWT.

Configure in backend/.env:
    ADMIN_PASSWORD_HASH=<bcrypt hash>    ← generate with: python generate-password-hash.py
    JWT_SECRET=<random hex>             ← generate with: python -c "import secrets; print(secrets.token_hex(32))"

If ADMIN_PASSWORD_HASH is not set, only requests from this computer are answered.
"""
import asyncio

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from api.auth import (TOKEN_HOURS, check_login_allowed, create_access_token, login_configured, rate_limit,
                      record_failed_login, verify_password)

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    password: str = Field(max_length=200)


@router.post(
    "/login",
    responses={
        503: {"description": "Login system disabled"},
        401: {"description": "Wrong password"},
        429: {"description": "Too many attempts"},
    },
)
async def login(request: Request, body: LoginRequest):
    ip = request.client.host if request.client else "unknown"
    check_login_allowed(ip)
    rate_limit(request, max_calls=5, window_secs=60)
    if not login_configured():
        raise HTTPException(
            status_code=503,
            detail="Login system not configured. Set ADMIN_PASSWORD_HASH in backend/.env",
        )
    if not await asyncio.to_thread(verify_password, body.password):
        record_failed_login(ip)
        raise HTTPException(status_code=401, detail="Wrong password")
    return {
        "access_token": create_access_token(),
        "token_type": "bearer",
        "expires_in": TOKEN_HOURS * 3600,
    }


@router.get("/status")
async def auth_status():
    """Whether the dashboard has to show its login page."""
    return {"auth_required": login_configured()}
