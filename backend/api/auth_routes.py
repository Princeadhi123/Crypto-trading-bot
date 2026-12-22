"""
Authentication endpoints — login with username/password, returns a JWT.

Configure in backend/.env:
    ADMIN_USERNAME=admin
    ADMIN_PASSWORD_HASH=<bcrypt hash>    ← generate with: python generate-password-hash.py
    JWT_SECRET=<random hex>             ← generate with: python -c "import secrets; print(secrets.token_hex(32))"

If ADMIN_PASSWORD_HASH is not set, only requests from this computer are answered.
"""
import asyncio

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from api.auth import (TOKEN_HOURS, check_login_allowed, create_access_token, login_configured, rate_limit,
                      record_failed_login, verify_login)

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=200)


@router.post(
    "/login",
    responses={
        503: {"description": "Login system disabled"},
        401: {"description": "Invalid username or password"},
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
    if not await asyncio.to_thread(verify_login, body.username, body.password):
        record_failed_login(ip)
        raise HTTPException(status_code=401, detail="Invalid username or password")
    return {
        "access_token": create_access_token(),
        "token_type": "bearer",
        "expires_in": TOKEN_HOURS * 3600,
    }


@router.get("/status")
async def auth_status():
    """Returns whether the login system is configured — used by frontend to decide whether to show login page."""
    return {
        "login_enabled": login_configured(),
        "auth_required": login_configured(),
    }
