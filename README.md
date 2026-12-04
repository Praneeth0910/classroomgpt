# ClassroomGPT v0.1

Multi-user Google Classroom assistant starter built with FastAPI, Google OAuth 2.0 and MCP.

## Run locally
1. Create a Google Cloud project; enable Google Classroom API.
2. Configure OAuth consent and create a Web application OAuth client.
3. Add redirect URI: `http://localhost:8000/auth/google/callback`.
4. Copy `.env.example` to `.env`; set Google client ID/secret and a long random APP_SECRET.
5. `python -m venv .venv`
6. Activate the environment, then `pip install -e ".[dev]"`
7. `uvicorn classroomgpt.main:app --reload`
8. Visit `http://localhost:8000/auth/google/start`.

MCP endpoint: `/mcp`. Tools: `list_courses`, `get_assignments`, `get_upcoming_deadlines`, `get_submission_status`, `get_course_materials`, `get_announcements`, `create_study_plan`.

## Important
This is a development scaffold, not production-ready. The callback displays a development bearer token for local MCP Inspector testing. Replace that with a proper MCP OAuth authorization-code flow before public use. Use managed PostgreSQL, KMS-backed token encryption, tenant isolation, rate limiting, audit logs, account deletion/export, privacy policy, Google OAuth verification and security review before launch.

The Drive scope is broad. If you only need Classroom attachment metadata/links, remove Drive scope. Drive file content access needs a carefully selected scope and Google verification review.
