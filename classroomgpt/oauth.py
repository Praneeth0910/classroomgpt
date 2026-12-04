import html
import secrets
from collections.abc import Sequence

import jwt
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from sqlalchemy import select

from .config import settings
from .db import GoogleAccount, SessionLocal
from .security import encrypt_secret, issue_app_token, revoke_app_token

router = APIRouter(prefix="/auth/google", tags=["Google OAuth"])
SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/classroom.courses.readonly",
    "https://www.googleapis.com/auth/classroom.coursework.me.readonly",
    "https://www.googleapis.com/auth/classroom.courseworkmaterials.readonly",
    "https://www.googleapis.com/auth/classroom.announcements.readonly",
]


def client_config():
    if not settings.google_client_id or not settings.google_client_secret:
        raise HTTPException(
            500, "Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env"
        )
    return {
        "web": {
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [settings.google_redirect_uri],
        }
    }


def _fetch_google_token(flow: Flow, code: str) -> None:
    try:
        flow.fetch_token(code=code)
    except Warning as exc:
        if not hasattr(exc, "old_scope") or not hasattr(exc, "new_scope"):
            raise
        raise HTTPException(
            400,
            "Google granted a different set of scopes. Select the intended account and approve the requested read-only scopes.",
        ) from None
    _validate_granted_scopes(flow.credentials.granted_scopes)


def _validate_granted_scopes(granted_scopes: Sequence[str] | None) -> None:
    if granted_scopes is None or set(granted_scopes) != set(SCOPES):
        raise HTTPException(
            400,
            "Google granted a different set of scopes. Select the intended account and approve the requested read-only scopes.",
        )


def _connected_response(email: str, account_id: str) -> HTMLResponse:
    body = f"<h2>Connected: {html.escape(email)}</h2>"
    if settings.app_env != "development":
        return HTMLResponse(body)
    token = html.escape(issue_app_token(account_id))
    return HTMLResponse(
        f"{body}<p>DEV ONLY MCP token:</p><textarea style='width:95%;height:90px'>{token}</textarea>",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/start")
def start():
    state = secrets.token_urlsafe(32)
    flow = Flow.from_client_config(client_config(), scopes=SCOPES, state=state)
    flow.redirect_uri = settings.google_redirect_uri
    url, _ = flow.authorization_url(
        access_type="offline",
        prompt="consent select_account",
    )
    code_verifier = flow.code_verifier
    if not code_verifier:
        raise HTTPException(500, "OAuth PKCE verifier was not generated")
    response = RedirectResponse(url)
    cookie_options = {
        "httponly": True,
        "secure": settings.app_env != "development",
        "samesite": "lax",
        "max_age": 600,
    }
    response.set_cookie("oauth_state", state, **cookie_options)
    response.set_cookie("oauth_code_verifier", code_verifier, **cookie_options)
    return response


@router.get("/callback")
def callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
):
    if error:
        raise HTTPException(400, f"Google authorization failed: {error}")
    saved = request.cookies.get("oauth_state")
    if not state or not saved or not secrets.compare_digest(state, saved):
        raise HTTPException(400, "Invalid OAuth state")
    code_verifier = request.cookies.get("oauth_code_verifier")
    if not code_verifier:
        raise HTTPException(400, "Missing OAuth code verifier")
    if not code:
        raise HTTPException(400, "Missing authorization code")
    flow = Flow.from_client_config(
        client_config(),
        scopes=SCOPES,
        state=state,
        code_verifier=code_verifier,
        autogenerate_code_verifier=False,
    )
    flow.redirect_uri = settings.google_redirect_uri
    _fetch_google_token(flow, code)
    creds = flow.credentials
    if not creds.refresh_token:
        raise HTTPException(
            400, "No refresh token returned; revoke access and reconnect."
        )
    info = (
        build("oauth2", "v2", credentials=creds, cache_discovery=False)
        .userinfo()
        .get()
        .execute()
    )
    import uuid

    db = SessionLocal()
    try:
        account = db.scalar(
            select(GoogleAccount).where(GoogleAccount.google_sub == info["id"])
        )
        if account is None:
            account = GoogleAccount(
                id=str(uuid.uuid4()),
                google_sub=info["id"],
                email=info["email"],
                refresh_token_encrypted=encrypt_secret(creds.refresh_token),
                scopes=" ".join(SCOPES),
            )
            db.add(account)
        else:
            account.email = info["email"]
            account.refresh_token_encrypted = encrypt_secret(creds.refresh_token)
        account_id = account.id
        db.commit()
    finally:
        db.close()
    response = _connected_response(info["email"], account_id)
    for cookie in ("oauth_state", "oauth_code_verifier"):
        response.delete_cookie(
            cookie,
            httponly=True,
            secure=settings.app_env != "development",
            samesite="lax",
        )
    return response


@router.post("/revoke")
def revoke(request: Request):
    scheme, separator, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not separator or not token:
        raise HTTPException(401, "A bearer token is required")
    try:
        revoke_app_token(token)
    except jwt.InvalidTokenError:
        raise HTTPException(401, "Invalid or expired bearer token") from None
    return {"status": "revoked"}
