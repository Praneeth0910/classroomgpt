from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: str = "development"
    app_secret: str = ""
    database_url: str = "sqlite:///./classroomgpt.db"
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/auth/google/callback"
    token_encryption_key: str = ""
    mcp_public_url: str = "http://localhost:8000/mcp"
    mcp_allowed_hosts: str = "localhost:8000,127.0.0.1:8000,testserver"
    mcp_allowed_origins: str = (
        "http://localhost:8000,http://127.0.0.1:8000,"
        "https://chatgpt.com,https://chat.openai.com"
    )
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @model_validator(mode="after")
    def validate_security_keys(self):
        if len(self.app_secret) < 32 or self.app_secret.isspace():
            raise ValueError(
                "APP_SECRET must be configured with at least 32 characters."
            )
        if self.app_secret == self.token_encryption_key:
            raise ValueError("APP_SECRET and TOKEN_ENCRYPTION_KEY must be different.")
        try:
            Fernet(self.token_encryption_key.encode("ascii"))
        except (ValueError, UnicodeEncodeError) as exc:
            raise ValueError(
                "TOKEN_ENCRYPTION_KEY must be a valid Fernet key."
            ) from exc
        allowed_hosts = self.allowed_mcp_hosts
        if not allowed_hosts:
            raise ValueError(
                "MCP_ALLOWED_HOSTS must contain at least one exact hostname."
            )
        if any(
            "*" in host
            or not urlsplit(f"//{host}").hostname
            or urlsplit(f"//{host}").netloc != host
            for host in allowed_hosts
        ):
            raise ValueError(
                "MCP_ALLOWED_HOSTS must contain exact hostnames and ports."
            )
        try:
            for host in allowed_hosts:
                if urlsplit(f"//{host}").port == 0:
                    raise ValueError
        except ValueError:
            raise ValueError("MCP_ALLOWED_HOSTS contains an invalid port.") from None
        allowed_origins = self.allowed_mcp_origins
        if any(
            "*" in origin
            or urlsplit(origin).scheme not in {"http", "https"}
            or not urlsplit(origin).netloc
            or urlsplit(origin).username
            or urlsplit(origin).password
            or urlsplit(origin).path not in {"", "/"}
            or urlsplit(origin).query
            or urlsplit(origin).fragment
            for origin in allowed_origins
        ):
            raise ValueError("MCP_ALLOWED_ORIGINS must contain exact HTTP(S) origins.")
        try:
            for origin in allowed_origins:
                if urlsplit(origin).port == 0:
                    raise ValueError
        except ValueError:
            raise ValueError("MCP_ALLOWED_ORIGINS contains an invalid port.") from None
        if self.app_env != "development":
            public_url = urlsplit(self.mcp_public_url)
            try:
                if public_url.port == 0:
                    raise ValueError
            except ValueError:
                raise ValueError("MCP_PUBLIC_URL contains an invalid port.") from None
            if (
                public_url.scheme != "https"
                or not public_url.hostname
                or public_url.username
                or public_url.password
                or public_url.path != "/mcp"
                or public_url.query
                or public_url.fragment
            ):
                raise ValueError(
                    "MCP_PUBLIC_URL must be a canonical HTTPS URL ending in /mcp."
                )
            if public_url.netloc.lower() not in {
                host.lower() for host in allowed_hosts
            }:
                raise ValueError(
                    "MCP_PUBLIC_URL host must be included in MCP_ALLOWED_HOSTS."
                )
            if any(urlsplit(origin).scheme != "https" for origin in allowed_origins):
                raise ValueError(
                    "MCP_ALLOWED_ORIGINS must use HTTPS outside development."
                )
        return self

    @property
    def allowed_mcp_hosts(self) -> list[str]:
        return [
            host.strip() for host in self.mcp_allowed_hosts.split(",") if host.strip()
        ]

    @property
    def allowed_mcp_origins(self) -> list[str]:
        return [
            origin.strip()
            for origin in self.mcp_allowed_origins.split(",")
            if origin.strip()
        ]

    @property
    def trusted_hosts(self) -> list[str]:
        hosts = {
            urlsplit(f"//{host}").hostname
            for host in self.allowed_mcp_hosts
            if urlsplit(f"//{host}").hostname
        }
        return sorted(hosts)


settings = Settings()
