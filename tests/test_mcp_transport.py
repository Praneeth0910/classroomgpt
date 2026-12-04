import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from mcp.server.transport_security import TransportSecurityMiddleware
from pydantic import ValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from classroomgpt import main
from classroomgpt.config import Settings, settings
from classroomgpt.main import app
from classroomgpt.mcp_server import mcp


def test_mcp_is_mounted_at_the_streamable_http_path():
    root_mount = next(
        route for route in app.routes if getattr(route, "path", None) in ("", "/")
    )

    assert any(route.path == "/mcp" for route in root_mount.app.routes)


def test_streamable_http_initialize_works_at_mcp_without_touching_local_database(
    monkeypatch,
):
    monkeypatch.setattr(main, "init_db", lambda: None)
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "route-test", "version": "1"},
        },
    }

    with TestClient(app) as client:
        response = client.post(
            "/mcp",
            json=request,
            headers={"accept": "application/json, text/event-stream"},
        )

    assert response.status_code == 200


def test_trusted_host_and_dns_rebinding_guards_are_enabled():
    assert any(
        middleware.cls is TrustedHostMiddleware for middleware in app.user_middleware
    )

    security = mcp.settings.transport_security
    assert security.enable_dns_rebinding_protection
    assert security.allowed_hosts == settings.allowed_mcp_hosts
    assert security.allowed_origins == settings.allowed_mcp_origins

    middleware = TransportSecurityMiddleware(security)
    assert middleware._validate_host("testserver")
    assert not middleware._validate_host("attacker.example")
    assert middleware._validate_origin("https://chatgpt.com")
    assert not middleware._validate_origin("https://attacker.example")


def test_production_public_url_requires_https_and_exact_allowed_host():
    common = {
        "_env_file": None,
        "app_env": "production",
        "app_secret": "test-only-signing-secret-with-enough-length",
        "token_encryption_key": Fernet.generate_key().decode(),
        "mcp_allowed_origins": "https://chatgpt.com",
    }

    with pytest.raises(ValidationError, match="MCP_PUBLIC_URL must be a canonical"):
        Settings(
            **common,
            mcp_public_url="http://tunnel.example/mcp",
            mcp_allowed_hosts="tunnel.example",
        )

    with pytest.raises(ValidationError, match="included in MCP_ALLOWED_HOSTS"):
        Settings(
            **common,
            mcp_public_url="https://tunnel.example/mcp",
            mcp_allowed_hosts="other.example",
        )

    with pytest.raises(ValidationError, match="canonical HTTPS URL ending in /mcp"):
        Settings(
            **common,
            mcp_public_url="https://tunnel.example/not-mcp",
            mcp_allowed_hosts="tunnel.example",
        )

    with pytest.raises(ValidationError, match="contains an invalid port"):
        Settings(
            **common,
            mcp_public_url="https://tunnel.example:bad/mcp",
            mcp_allowed_hosts="tunnel.example:bad",
        )

    configured = Settings(
        **common,
        mcp_public_url="https://tunnel.example/mcp",
        mcp_allowed_hosts="tunnel.example,localhost:8000",
    )
    assert configured.trusted_hosts == ["localhost", "tunnel.example"]
