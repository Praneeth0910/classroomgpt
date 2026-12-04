# Public launch blockers

- Replace development token display with a real MCP OAuth authorization-code flow, short-lived access tokens, refresh-token rotation, audience checks and secure delivery.
- Move SQLite to managed PostgreSQL and add migrations.
- Use KMS/envelope encryption for refresh tokens; rotate keys.
- Add tenant ownership checks, account deletion, data export and token revocation.
- Add CSRF protections, strict redirect URI allowlists, secure cookies and OAuth nonce/state validation.
- Add rate limits, abuse prevention, audit logging and redacted structured logs.
- Complete Google OAuth verification and applicable sensitive/restricted-scope review.
- Publish privacy policy and terms; document data retention and deletion.
- Add integration tests using a dedicated Google Workspace for Education test domain.
- Add Drive API only if needed for reading attachment contents; request the narrowest suitable scope.
- Add background sync and notifications only after reliable change tracking and consent are designed.
