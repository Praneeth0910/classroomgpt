import secrets
import time

import jwt
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import delete

from .config import settings
from .db import RevokedAppToken, SessionLocal

APP_TOKEN_TTL_SECONDS = 3600


def _fernet() -> Fernet:
    return Fernet(settings.token_encryption_key.encode("ascii"))


def encrypt_secret(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt_secret(value: str) -> str:
    try:
        return _fernet().decrypt(value.encode()).decode()
    except UnicodeDecodeError:
        raise InvalidToken from None


def issue_app_token(account_id: str) -> str:
    issued_at = int(time.time())
    return jwt.encode(
        {
            "sub": account_id,
            "aud": "classroomgpt-mcp",
            "iat": issued_at,
            "exp": issued_at + APP_TOKEN_TTL_SECONDS,
            "jti": secrets.token_urlsafe(16),
        },
        settings.app_secret,
        algorithm="HS256",
    )


def _decode_app_token(token: str) -> dict:
    return jwt.decode(
        token,
        settings.app_secret,
        algorithms=["HS256"],
        audience="classroomgpt-mcp",
        options={"require": ["sub", "iat", "exp", "jti"]},
    )


def _is_revoked(jti: str) -> bool:
    with SessionLocal() as db:
        return db.get(RevokedAppToken, jti) is not None


def verify_app_token(token: str) -> str:
    claims = _decode_app_token(token)
    if _is_revoked(claims["jti"]):
        raise jwt.InvalidTokenError("App token has been revoked.")
    return str(claims["sub"])


def revoke_app_token(token: str) -> None:
    claims = _decode_app_token(token)
    with SessionLocal() as db:
        db.execute(
            delete(RevokedAppToken).where(
                RevokedAppToken.expires_at <= int(time.time())
            )
        )
        if db.get(RevokedAppToken, claims["jti"]) is None:
            db.add(RevokedAppToken(jti=claims["jti"], expires_at=int(claims["exp"])))
            db.commit()
