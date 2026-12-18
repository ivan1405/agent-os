from datetime import datetime

from fastapi import Response

from agentos_identity.application.auth import IssuedTokens

ACCESS_COOKIE = "agentos_at"
REFRESH_COOKIE = "agentos_rt"
REFRESH_PATH = "/api/v1/auth"


def set_session_cookies(
    response: Response, issued: IssuedTokens, *, secure: bool, now: datetime
) -> None:
    response.set_cookie(
        ACCESS_COOKIE,
        issued.access_token,
        max_age=issued.expires_in,
        path="/",
        secure=secure,
        httponly=True,
        samesite="lax",
    )
    if issued.refresh_token is not None:
        remaining = int((issued.session.expires_at - now).total_seconds())
        response.set_cookie(
            REFRESH_COOKIE,
            issued.refresh_token,
            max_age=max(remaining, 0),
            path=REFRESH_PATH,
            secure=secure,
            httponly=True,
            samesite="strict",
        )
    response.headers["Cache-Control"] = "no-store"


def clear_session_cookies(response: Response, *, secure: bool) -> None:
    response.delete_cookie(ACCESS_COOKIE, path="/", secure=secure, httponly=True, samesite="lax")
    response.delete_cookie(
        REFRESH_COOKIE, path=REFRESH_PATH, secure=secure, httponly=True, samesite="strict"
    )
