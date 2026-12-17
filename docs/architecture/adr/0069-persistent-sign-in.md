# ADR-0069: A signed-in person stays signed in until they sign out

Status: **Accepted** (2026-12-18, at the owner's explicit direction). Amends
`.claude/rules/frontend.md` #5 and the "never persisted" note in `frontend/src/shared/stores/authStore.ts`.

## Decision
- **Mobile.** The refresh token was already kept in secure storage and restored at launch, so an app
  update does not sign anyone out. Two gaps are closed: (1) a server error (5xx, 429) at launch or
  during a renewal no longer ends the session, only the server *refusing* the token (400/401/403)
  does; (2) the refresh token now lives **365 days, renewed on every use**
  (`refresh_token_ttl_seconds`, was 14 days), so a person who is active, or who opens the app now and
  then, is never asked again until they press Sign out.
- **Web.** The refresh token is also kept in `localStorage` (`raad.refresh_token`) and exchanged at
  startup, so a reload or a closed tab does not sign anyone out. The access token stays in memory.
  Another tab's newer token is adopted before a refresh, so two tabs do not sign each other out.
  Sign out revokes the token on the server and removes it here.

## Consequences and risk
- A script injected into the dashboard could read the stored refresh token. That is the risk the old
  rule existed to avoid; the defences are the absence of user-supplied HTML and the CSP. Reversing this
  is one file (`authStore.ts`).
- The per-role concurrent-session cap (ADR-0019) still applies and still revokes the oldest tokens.
- An Android update keeps the sign-in only when it is signed with the same key as the installed app.
  A debug-signed build cannot update a release-signed one (uninstall required, which erases it).
