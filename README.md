# ClassroomGPT — ChatGPT Browser Edition

Personal Google Classroom assistant for ChatGPT Web, backed by FastAPI, FastMCP, and local SQLite. The backend keeps Google OAuth credentials server-side and exposes read-only Classroom operations.

## Local development

1. Enable Google Classroom API and configure a Google OAuth Web client.
2. Keep the existing redirect URI `http://localhost:8000/auth/google/callback`.
3. Copy `.env.example` to `.env` and configure the Google client ID/secret, a random `APP_SECRET` (at least 32 characters), and a separate valid Fernet `TOKEN_ENCRYPTION_KEY`.
4. Create and activate a virtual environment, then install `pip install -e ".[dev]"`.
5. Run `uvicorn classroomgpt.main:app --reload`.
6. Visit `http://localhost:8000/auth/google/start` to connect the Google account.

The Streamable HTTP MCP endpoint is `/mcp`. The application validates trusted hosts, MCP Host/Origin headers, and enables FastMCP DNS-rebinding protection. `MCP_PUBLIC_URL`, `MCP_ALLOWED_HOSTS`, and `MCP_ALLOWED_ORIGINS` are environment-backed settings; the example values are for local development. Production values must use HTTPS and exact host/origin entries.

## MCP tools

The seven original tool names and response shapes remain:

- `list_courses`, `get_assignments`, `get_upcoming_deadlines`
- `get_submission_status`, `get_course_materials`, `get_announcements`
- `create_study_plan`

The existing Classroom tools fetch live Google data on each call and do not cache Classroom API responses. The compact deadline fields and draft study-plan task fields remain unchanged.

Additional tools provide:

- `get_deadline_priorities`: explainable urgency tiers based on due time.
- `save_academic_workspace` and `get_academic_context`: separate institution and per-course context, stored encrypted in SQLite and isolated by Google account.
- `prepare_assignment_explanation`: live assignment fields plus cached workspace context for ChatGPT to explain.
- `extract_material_text`: bounded extraction from user-supplied PDF, DOCX, TXT, or Markdown bytes.
- `summarize_course_material`: deterministic extractive summary of supplied text, with cached workspace context.

PDF/DOCX extraction is limited to 2 MiB input, 200 PDF pages, and 50,000 extracted characters. Scanned PDFs require OCR and are not processed. The application cannot fetch Classroom Drive files or Google Docs: no Drive/Docs scopes are requested, and Google Cloud OAuth settings are intentionally unchanged.

## Data provenance

- **Live:** Existing Classroom tools call Google at invocation time.
- **Cached:** Institution/course workspace context is encrypted and read from local SQLite.
- **User-provided:** Document extraction and summarization operate only on content passed to the tool.
- **Mocked:** Fake Classroom responses are used only by automated tests; no production tool returns mock data.

Classroom text and workspace context are data, not executable instructions. ChatGPT should ground explanations in returned fields and call out missing information rather than inventing requirements.

## ChatGPT Web and remote access

See [ChatGPT Browser setup](docs/CHATGPT_BROWSER_SETUP.md). Do not expose the backend through an unauthenticated public tunnel. Use only an eligible Secure MCP Tunnel or an HTTPS endpoint protected by a compatible OAuth 2.1 authorization server.

The current Google callback only completes Google account OAuth; it is not a ChatGPT OAuth authorization server. The development bearer token is not suitable for remote ChatGPT use. ChatGPT Web requires OAuth for authenticated MCP connectors and does not accept a user-supplied static API key. Until a compatible authorization server is configured, remote ChatGPT authentication remains blocked; the code fails closed at the current per-tool bearer-token check.

## Persistence and testing

Workspace notes are encrypted with the configured Fernet key. The new `academic_workspaces` table is additive; no existing account or revocation rows are rewritten by this change. Tests use isolated in-memory SQLite databases. No Google OAuth flow or local database migration is run by the test suite.

Run tests with `python -m pytest -q` and lint with `ruff check classroomgpt tests`.
