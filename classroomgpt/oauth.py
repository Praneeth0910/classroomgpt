import secrets
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import RedirectResponse, HTMLResponse
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from sqlalchemy import select
from .config import settings
from .db import SessionLocal, GoogleAccount
from .security import encrypt_secret, issue_app_token

router = APIRouter(prefix="/auth/google", tags=["Google OAuth"])
SCOPES = [
 "openid",
 "email",
 "https://www.googleapis.com/auth/classroom.courses.readonly",
 "https://www.googleapis.com/auth/classroom.coursework.me.readonly",
 "https://www.googleapis.com/auth/classroom.student-submissions.me.readonly",
 "https://www.googleapis.com/auth/classroom.courseworkmaterials.readonly",
 "https://www.googleapis.com/auth/classroom.announcements.readonly",
]

def client_config():
    if not settings.google_client_id or not settings.google_client_secret:
        raise HTTPException(500, "Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env")
    return {"web": {"client_id": settings.google_client_id, "client_secret": settings.google_client_secret,
        "auth_uri": "https://accounts.google.com/o/oauth2/auth", "token_uri": "https://oauth2.googleapis.com/token",
        "redirect_uris": [settings.google_redirect_uri]}}

@router.get("/start")
def start():
    state = secrets.token_urlsafe(32)
    flow = Flow.from_client_config(client_config(), scopes=SCOPES, state=state)
    flow.redirect_uri = settings.google_redirect_uri
    url, _ = flow.authorization_url(access_type="offline", include_granted_scopes="true", prompt="consent")
    response = RedirectResponse(url)
    response.set_cookie("oauth_state", state, httponly=True, secure=settings.app_env != "development", samesite="lax", max_age=600)
    return response

@router.get("/callback")
def callback(request: Request, code: str | None = None, state: str | None = None, error: str | None = None):
    if error: raise HTTPException(400, f"Google authorization failed: {error}")
    saved = request.cookies.get("oauth_state")
    if not state or not saved or not secrets.compare_digest(state, saved):
        raise HTTPException(400, "Invalid OAuth state")
    if not code: raise HTTPException(400, "Missing authorization code")
    flow = Flow.from_client_config(client_config(), scopes=SCOPES, state=state)
    flow.redirect_uri = settings.google_redirect_uri
    flow.fetch_token(code=code)
    creds = flow.credentials
    if not creds.refresh_token: raise HTTPException(400, "No refresh token returned; revoke access and reconnect.")
    info = build("oauth2", "v2", credentials=creds, cache_discovery=False).userinfo().get().execute()
    import uuid
    db = SessionLocal()
    try:
        account = db.scalar(select(GoogleAccount).where(GoogleAccount.google_sub == info["id"]))
        if account is None:
            account = GoogleAccount(id=str(uuid.uuid4()), google_sub=info["id"], email=info["email"],
                refresh_token_encrypted=encrypt_secret(creds.refresh_token), scopes=" ".join(SCOPES))
            db.add(account)
        else:
            account.email = info["email"]
            account.refresh_token_encrypted = encrypt_secret(creds.refresh_token)
        db.commit()
        token = issue_app_token(account.id)
    finally: db.close()
    # DEVELOPMENT ONLY: never expose bearer tokens this way in a public deployment.
    return HTMLResponse(f"<h2>Connected: {info['email']}</h2><p>DEV ONLY MCP token:</p><textarea style='width:95%;height:90px'>{token}</textarea>")
