# ChatGPT Browser Edition setup

## Local backend

- Run the FastAPI app on the user's own computer.
- Confirm `GET /health` and the Streamable HTTP endpoint `/mcp` locally.
- Keep Google client credentials and refresh tokens on the backend. MCP tools return only Classroom data, workspace context, and document text requested by the user.
- Existing Google OAuth settings and the localhost redirect URI are not changed by this setup.

## Secure remote access

Do not use an unauthenticated public tunnel. Connect only through an eligible Secure MCP Tunnel or a user-managed HTTPS endpoint with authenticated access.

For a remote HTTPS host, set environment variables without placing secrets in ChatGPT:

- `MCP_PUBLIC_URL`: canonical HTTPS resource URL ending in `/mcp`.
- `MCP_ALLOWED_HOSTS`: comma-separated exact Host values, including the tunnel's assigned hostname (and port if the Host header includes one).
- `MCP_ALLOWED_ORIGINS`: comma-separated exact HTTPS origins used by ChatGPT Web.

Wildcard hosts and origins are rejected. FastMCP validates Host and Origin headers for DNS-rebinding protection, while FastAPI applies TrustedHostMiddleware to the application routes. Reconfigure the exact host list when a tunnel hostname changes. Never allow `*` or an entire tunnel-provider domain.

## Authentication blocker

ChatGPT Web's authenticated remote MCP connection uses OAuth 2.1 authorization-code flow with PKCE and protected-resource/authorization-server metadata. A development bearer token is not an OAuth provider, and ChatGPT does not accept a custom API key as a substitute. The current backend has not yet been connected to a compatible authorization server. Do not expose `/mcp` remotely until that issuer, token audience/resource validation, and consent flow are implemented and tested.

The existing Google OAuth redirect is `http://localhost:8000/auth/google/callback`. Do not change Google Cloud settings or retry OAuth as part of this setup. A remote OAuth login bridge or a configured, compatible authorization server must be designed and security-tested before ChatGPT can authenticate remotely.

## Material access limits

`get_course_materials` returns live Classroom metadata and attachment links only. It does not retrieve Drive or Google Docs content. The extraction tool accepts user-supplied bytes and processes PDF, DOCX, TXT, or Markdown locally; no Drive/Docs scope is requested.
