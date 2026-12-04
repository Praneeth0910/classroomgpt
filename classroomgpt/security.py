import base64, hashlib, jwt
from cryptography.fernet import Fernet
from .config import settings

def _fernet():
    key = settings.token_encryption_key.encode() if settings.token_encryption_key else base64.urlsafe_b64encode(hashlib.sha256(settings.app_secret.encode()).digest())
    return Fernet(key)

def encrypt_secret(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()

def decrypt_secret(value: str) -> str:
    return _fernet().decrypt(value.encode()).decode()

def issue_app_token(account_id: str) -> str:
    return jwt.encode({"sub": account_id, "aud": "classroomgpt-mcp"}, settings.app_secret, algorithm="HS256")

def verify_app_token(token: str) -> str:
    return str(jwt.decode(token, settings.app_secret, algorithms=["HS256"], audience="classroomgpt-mcp")["sub"])
