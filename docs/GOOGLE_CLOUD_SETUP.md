# Google Cloud setup

1. Create a Google Cloud project.
2. Enable Google Classroom API.
3. Configure OAuth consent screen / Google Auth Platform. Add app name, support email and developer contact.
4. During development, keep publishing status in Testing and add test users.
5. Create OAuth Client ID → Web application.
6. Add authorized redirect URI `http://localhost:8000/auth/google/callback`.
7. Put client ID and secret in `.env`.
8. Review Google's current scope verification and user-data policy before public release.

Requested scopes are listed in `classroomgpt/oauth.py`. Do not commit `.env` or tokens.
