# Remote MCP readiness checklist

This project targets one user's ChatGPT Web workflow. It is not a public SaaS deployment or a multi-tenant dashboard.

## Required before remote ChatGPT connection

- Configure a compatible OAuth 2.1 authorization server for ChatGPT MCP clients.
- Verify PKCE (`S256`), client registration, token audience/resource checks, required read-only MCP scope, token expiry, refresh rotation, and revocation.
- Use an HTTPS `MCP_PUBLIC_URL` ending in `/mcp`.
- Set exact `MCP_ALLOWED_HOSTS` and `MCP_ALLOWED_ORIGINS`; wildcard hosts/origins are rejected.
- Use only an eligible Secure MCP Tunnel or an authenticated HTTPS endpoint. Never expose an unauthenticated public tunnel.
- Keep Google client secrets and refresh tokens on the backend; never send them to ChatGPT.
- Confirm `/mcp` is Streamable HTTP and the FastMCP session manager is started through the FastAPI lifespan.

The current Google OAuth callback is configured for localhost and the app does not yet provide the OAuth authorization server required by ChatGPT Web. Remote ChatGPT authentication is therefore blocked. Do not expose the endpoint remotely until the issuer and login flow are implemented and tested.

## Data and account handling

- Classroom API access remains read-only; no Drive/Docs content is downloaded.
- Refresh tokens and academic workspace context are encrypted with the configured Fernet key.
- Workspace records are account-scoped; tests use isolated in-memory SQLite.
- Live Classroom results are not cached. Workspace context is local cached data; mock responses are test-only.
- Scanned PDFs require OCR and are not extracted. User-supplied PDF/DOCX extraction has strict byte, page, and text limits.

## Operational checks

- Keep `.env` out of version control and configure distinct application-signing and token-encryption keys.
- Run the complete test suite and Ruff checks before connecting ChatGPT.
- Verify token revocation and reconnection behavior without exposing bearer tokens in logs or tool results.
- Do not start a tunnel, deploy publicly, or change Google Cloud OAuth settings as part of this checklist.
