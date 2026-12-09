# FastAPI-owned browser sessions

**Status** · Proposed for review

## Motivation

A separately built web console can already use AgenticOS's HTTP API and chat
WebSocket. Browser sign-in still needs an adapter. The bundled Next.js console
forwards sign-in to FastAPI and stores the returned credentials in HttpOnly
cookies. Its HTTP proxy then turns the access cookie into a bearer header.
The chat WebSocket already accepts the `agenticos_access_token` cookie when
the browser sends it on the handshake.

Give a separately hosted frontend a supported way to use the same credentials
and session lifecycle. Serve the static frontend, HTTP API, and WebSocket
through one public HTTPS origin. A reverse proxy can serve the frontend files
and forward API requests and WebSocket upgrades to FastAPI.

## Proposed contract

- Add an explicit browser mode to the existing password login and MFA completion
  endpoints. Issue the access and refresh tokens as HttpOnly cookies and keep
  both values out of the browser-mode response body. The frontend can read the
  user profile from `GET /api/v1/auth/me`. Issue cookies only when sign-in has
  completed.
- Let the existing refresh and logout endpoints accept the refresh cookie in
  browser mode. Reuse session rotation, reuse detection, expiration and
  revocation. Refresh replaces both cookies. Logout revokes the session and
  clears both cookies using the attributes with which they were set.
- Accept the access cookie in the HTTP authentication dependency for requests
  that use cookie authentication. Keep bearer and API-key authentication
  compatible. An explicit credential takes precedence, and a failed explicit
  credential must never fall back to a different identity from a cookie.
- Reuse the existing access-cookie fallback on `/api/v1/ws/agent` and keep the
  current token-subprotocol clients working. A cookie-authenticated socket must
  pass an Origin check before it is accepted. Preserve workspace membership
  validation and session reauthorization. Use the current `X-Organization-Id`
  header on HTTP requests and the `organization_id` parameter on chat.
- Keep the first implementation focused on password sign-in, MFA, session
  refresh, logout and chat. OAuth, LDAP, magic links and other sign-in methods
  can adopt the browser contract in follow-up changes.

## Browser security

Set Secure, HttpOnly, and SameSite attributes on host-only cookies. Scope the
access cookie so both the API and chat handshake receive it. Scope the refresh
cookie to the auth paths that need it. Use the configured public origin as the
trust boundary, including behind a reverse proxy. Enforce CSRF checks on
cookie-authenticated state changes and on browser-mode login, MFA completion,
refresh and logout. Reject WebSocket handshakes using cookies from untrusted
origins. Keep identity resolution, tenant scoping and resource grants in the
existing authorization path.

## Verification for implementation

- Sign in from a minimal same-origin SPA, reload, select a permitted workspace,
  fetch chat history and stream a reply over a cookie-authenticated WebSocket.
  Refresh and reconnect, then sign out and verify that the revoked session
  cannot read history or continue using its socket.
- Cover password login with and without MFA, rotation across concurrent
  refreshes, cookie flags and scope, and expired or revoked sessions.
- Reject cross-origin cookie-authenticated writes and WebSocket handshakes.
  Reject attempts to select a workspace the account cannot access.
- Verify existing bearer, API-key and token-subprotocol clients. Verify that
  an invalid explicit credential cannot fall back to a valid cookie and that
  token values never appear in browser-mode response bodies.
