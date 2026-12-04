import os
import time

import jwt
import pytest
from cryptography.fernet import Fernet, InvalidToken
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

os.environ["APP_SECRET"] = "test-only-app-secret-that-is-long-enough"
os.environ["TOKEN_ENCRYPTION_KEY"] = Fernet.generate_key().decode()

from classroomgpt import oauth, security
from classroomgpt.config import Settings
from classroomgpt.db import Base, GoogleAccount
from classroomgpt.security import (
    decrypt_secret,
    encrypt_secret,
    issue_app_token,
    verify_app_token,
)


@pytest.fixture
def auth_db(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(security, "SessionLocal", session_factory)
    yield
    engine.dispose()


def test_encryption_roundtrip():
    assert (
        decrypt_secret(encrypt_secret("sample-refresh-token")) == "sample-refresh-token"
    )


def test_decryption_rejects_non_utf8_fernet_payload():
    key = security.settings.token_encryption_key.encode("ascii")
    encrypted = Fernet(key).encrypt(b"\xff").decode("ascii")

    with pytest.raises(InvalidToken):
        decrypt_secret(encrypted)


def test_token_roundtrip(auth_db):
    assert verify_app_token(issue_app_token("account-1")) == "account-1"


def test_app_token_expires(auth_db):
    issued_at = int(time.time()) - 120
    token = jwt.encode(
        {
            "sub": "account-1",
            "aud": "classroomgpt-mcp",
            "iat": issued_at,
            "exp": issued_at + 60,
            "jti": "expired-token",
        },
        security.settings.app_secret,
        algorithm="HS256",
    )
    with pytest.raises(jwt.ExpiredSignatureError):
        verify_app_token(token)


def test_revoked_app_token_is_rejected(auth_db):
    token = issue_app_token("account-1")
    assert verify_app_token(token) == "account-1"
    security.revoke_app_token(token)
    with pytest.raises(jwt.InvalidTokenError, match="revoked"):
        verify_app_token(token)


def test_callback_only_displays_token_in_development(monkeypatch):
    monkeypatch.setattr(oauth.settings, "app_env", "production")
    monkeypatch.setattr(
        oauth,
        "issue_app_token",
        lambda account_id: pytest.fail(
            "Production callback must not issue a development token."
        ),
    )
    response = oauth._connected_response("student@example.com", "account-1")
    body = response.body.decode()
    assert "student@example.com" in body
    assert "DEV ONLY MCP token" not in body


def test_callback_keeps_development_token_for_local_testing(monkeypatch):
    monkeypatch.setattr(oauth.settings, "app_env", "development")
    monkeypatch.setattr(
        oauth, "issue_app_token", lambda account_id: "test-bearer-token"
    )
    response = oauth._connected_response("student@example.com", "account-1")
    assert "test-bearer-token" in response.body.decode()
    assert response.headers["cache-control"] == "no-store"


def test_scope_mismatch_returns_clear_oauth_error():
    scope_warning = Warning("scope mismatch")
    scope_warning.old_scope = ("requested-scope",)
    scope_warning.new_scope = ("granted-scope",)

    class FakeFlow:
        def fetch_token(self, **kwargs):
            raise scope_warning

    with pytest.raises(HTTPException, match="different set of scopes"):
        oauth._fetch_google_token(FakeFlow(), "authorization-code")


def test_exact_scope_grant_is_accepted():
    oauth._validate_granted_scopes(oauth.SCOPES)


def test_missing_scope_is_rejected():
    granted_scopes = list(oauth.SCOPES)
    granted_scopes.remove(
        "https://www.googleapis.com/auth/classroom.coursework.me.readonly"
    )
    with pytest.raises(HTTPException, match="different set of scopes"):
        oauth._validate_granted_scopes(granted_scopes)


def test_unexpected_scope_is_rejected():
    with pytest.raises(HTTPException, match="different set of scopes"):
        oauth._validate_granted_scopes([*oauth.SCOPES, "email"])


def test_oauth_callback_saves_encrypted_refresh_token(monkeypatch, auth_db):
    callback_flow_options = {}
    authorization_options = {}

    class FakeCredentials:
        refresh_token = "sample-refresh-token"
        granted_scopes = tuple(oauth.SCOPES)

    class FakeFlow:
        def __init__(self, state, code_verifier=None):
            self.state = state
            self.code_verifier = code_verifier
            self.credentials = FakeCredentials()

        @classmethod
        def from_client_config(cls, *args, **kwargs):
            callback_flow_options.update(kwargs)
            return cls(kwargs["state"], kwargs.get("code_verifier"))

        def authorization_url(self, **kwargs):
            authorization_options.update(kwargs)
            self.code_verifier = self.code_verifier or "test-code-verifier"
            return "https://accounts.google.test/auth", self.state

        def fetch_token(self, **kwargs):
            assert kwargs["code"] == "authorization-code"
            assert self.code_verifier == "test-code-verifier"

    class FakeUserInfo:
        def get(self):
            return self

        def execute(self):
            return {"id": "google-account-1", "email": "student@example.com"}

    class FakeGoogleService:
        def userinfo(self):
            return FakeUserInfo()

    monkeypatch.setattr(oauth, "Flow", FakeFlow)
    monkeypatch.setattr(oauth, "client_config", dict)
    monkeypatch.setattr(oauth, "build", lambda *args, **kwargs: FakeGoogleService())
    monkeypatch.setattr(oauth, "SessionLocal", security.SessionLocal)
    monkeypatch.setattr(
        oauth, "issue_app_token", lambda account_id: "test-bearer-token"
    )

    app = FastAPI()
    app.include_router(oauth.router)
    with TestClient(app) as client:
        start_response = client.get("/auth/google/start", follow_redirects=False)
        assert start_response.status_code == 307
        state = client.cookies.get("oauth_state")
        assert state
        assert client.cookies.get("oauth_code_verifier") == "test-code-verifier"
        response = client.get(
            "/auth/google/callback",
            params={"code": "authorization-code", "state": state},
        )

    assert response.status_code == 200
    assert authorization_options["prompt"] == "consent select_account"
    assert "include_granted_scopes" not in authorization_options
    assert callback_flow_options["code_verifier"] == "test-code-verifier"
    assert callback_flow_options["autogenerate_code_verifier"] is False
    assert "test-bearer-token" in response.text
    with security.SessionLocal() as db:
        account = db.query(GoogleAccount).filter_by(google_sub="google-account-1").one()
        assert (
            security.decrypt_secret(account.refresh_token_encrypted)
            == "sample-refresh-token"
        )


def test_settings_rejects_default_application_secret():
    with pytest.raises(ValidationError, match="APP_SECRET"):
        Settings(
            _env_file=None,
            app_secret="development-only-change-me",
            token_encryption_key=Fernet.generate_key().decode(),
        )


def test_settings_requires_valid_fernet_key():
    with pytest.raises(ValidationError, match="TOKEN_ENCRYPTION_KEY"):
        Settings(
            _env_file=None,
            app_secret="test-only-app-secret-that-is-long-enough",
            token_encryption_key="",
        )
