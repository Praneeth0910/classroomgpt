# Google OAuth setup for local Classroom access

1. Create a Google Cloud project.
2. Enable Google Classroom API.
3. Configure OAuth consent screen / Google Auth Platform. Add app name, support email and developer contact.
4. During development, keep publishing status in Testing and add test users.
5. Create OAuth Client ID → Web application.
6. Add authorized redirect URI `http://localhost:8000/auth/google/callback`.
7. Put client ID and secret in `.env`.
8. The app requests the four read-only Classroom scopes and the `openid` / `userinfo.email` identity scopes listed in `classroomgpt/oauth.py`.

Do not add Drive or Google Docs scopes for this edition. The application returns Classroom attachment metadata only; PDF and document extraction accepts user-supplied bytes and does not download Classroom files.

Do not commit `.env`, client secrets, refresh tokens, or access tokens. This setup does not change Google Cloud configuration or retry OAuth.

The localhost callback supports the existing local Google connection. It is not, by itself, the OAuth authorization server required by ChatGPT Web for a remote MCP connector. See [ChatGPT Browser setup](CHATGPT_BROWSER_SETUP.md) before considering any remote connection.
