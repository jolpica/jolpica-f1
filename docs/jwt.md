[← Documentation Home](/docs/README.md)
# JWT Access Tokens

jolpica-f1 issues short-lived RS256 JWT access tokens. The reverse proxy (Caddy, in jolpica-f1-deploy) verifies them
and applies per-tier rate limits and per-token browser origins without calling the API. Django accepts the same tokens
as `Authorization: Bearer <jwt>`, alongside knox `Authorization: Token <token>` API tokens.

## Endpoints

| Endpoint | Auth | Response |
|---|---|---|
| `POST /auth/jwt/` | knox token only (`Authorization: Token jolp...`) | `{"access": "<jwt>", "expires_at": "<ISO 8601>"}`, a 1 hour token. `401` for anonymous or JWT-authenticated requests (a JWT can't renew itself). `503` when no signing key is configured. |
| `GET /.well-known/jwks.json` | none | `{"keys": [...]}` with the public keys that verify tokens. `{"keys": []}` when none are configured. |
| Admin → Knox → Auth tokens → **Generate JWT** | staff with the "add auth token" permission | Issues a JWT for any user, expiring in 1 to 365 days (default 30). The token is shown once. |

## Claims contract

Header:
```json
{"alg": "RS256", "typ": "JWT", "kid": "<RFC 7638 SHA-256 thumbprint of the signing key>"}
```

Payload (example):
```json
{
  "token_type": "access",
  "exp": 1798403414,
  "iat": 1798399814,
  "jti": "bcd28bd3ea814a8b9d3cc09e46561639",
  "sub": "42",
  "tier": "gold",
  "origins": ["https://example.com"],
  "aud": "jolpica-f1-api",
  "iss": "https://api.jolpi.ca"
}
```

| Claim | Notes |
|---|---|
| `iss` | Always `https://api.jolpi.ca`. |
| `aud` | Always `jolpica-f1-api`. |
| `sub` | The user's id, always a **string** (the proxy rejects numeric `sub`). |
| `tier` | `free`, `bronze`, `silver` or `gold`, from the user's API profile when the token was issued. |
| `origins` | Only present when the user has allowed origins. Lowercase `scheme://host[:port]` values with no path; the proxy rejects requests whose `Origin` header isn't listed. Browser-only anti-embedding, not access control. |
| `exp`, `iat`, `jti` | Always set. A token without `exp` is rejected by Django and the proxy. |
| `token_type` | Always `access` (added by djangorestframework-simplejwt). |

A user's tier and allowed origins are edited on their User page in the admin (the "API profile" section). Users
without a profile are treated as `free` with no origins, and a profile is created the first time they get a token.
Changes only apply to tokens issued afterwards: an existing token keeps its claims until it expires.

## Configuration

| Environment variable | Purpose |
|---|---|
| `JWT_PRIVATE_KEY` | PEM RSA private key (PKCS#8 or PKCS#1) that signs new tokens. Its public key is published in the JWKS. Newlines may be written as `\n` on one line. Unset: issuance returns 503, and only `JWT_ADDITIONAL_PUBLIC_KEYS` are published. |
| `JWT_ADDITIONAL_PUBLIC_KEYS` | Any number of concatenated PEM public keys (`-----BEGIN PUBLIC KEY-----`) that are published and accepted but never sign: the next key before a rotation, and previous keys until their tokens expire. |

Fixed settings (`SIMPLE_JWT` in `jolpica_api/settings.py`): RS256, issuer `https://api.jolpi.ca`, audience
`jolpica-f1-api`, user id claim `sub`, access token lifetime 1 hour. Admin-issued tokens default to 30 days, with a
maximum of 365 (`JWT_ADMIN_DEFAULT_LIFETIME`, `JWT_ADMIN_MAX_LIFETIME`).

### Generating a key pair
```bash
openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out jwt_private.pem
openssl pkey -in jwt_private.pem -pubout -out jwt_public.pem

# For a .env file, put the private key on one line
echo "JWT_PRIVATE_KEY=\"$(awk 'BEGIN{ORS="\\n"}1' jwt_private.pem)\""
```
Keep the private key secret. Only Django needs it; the proxy only needs the exported JWKS.

## Proxy integration

The proxy verifies tokens against a **static `proxy/jwks.json`** served on its loopback listener (`JWT_JWK_URL`
stays pointed there). It doesn't fetch the JWKS from Django, because the proxy re-fetches the JWKS, unthrottled, for
every token with an unknown `kid`. Export the key set with:
```bash
python manage.py export_jwks path/to/jolpica-f1-deploy/proxy/jwks.json  # or "-" for stdout
```
The output is identical to `/.well-known/jwks.json`. The command refuses to write an empty key set (which would make
the proxy reject every JWT) unless `--allow-empty` is passed.

The proxy forwards the `Authorization` header unchanged, and Django verifies the token again itself. Django ignores
the proxy's `X-Jolpica-User`/`X-Jolpica-Tier` request headers.

## Key rotation

The proxy caches the JWKS and refreshes it every 15 minutes, so:

1. Generate the new key pair. Add the **new public key** to `JWT_ADDITIONAL_PUBLIC_KEYS`, deploy, and run
   `export_jwks` for the proxy. Both keys are now published; the old key still signs.
2. Wait **at least 15 minutes** so every proxy has the new key.
3. Make the new key `JWT_PRIVATE_KEY`, and move the **old public key** into `JWT_ADDITIONAL_PUBLIC_KEYS`. Deploy
   and export again.
4. Remove the old public key once every token it signed has expired: 1 hour for exchanged tokens, but up to 365 days
   for admin-issued tokens. Removing it sooner revokes those tokens.

**Emergency revocation:** remove a key from both env vars and re-export the JWKS. Every token signed by that key is
rejected by Django immediately, and by the proxy after its next refresh (up to 15 minutes, or immediately after a
proxy restart). Individual tokens can't be revoked.

## Authentication behaviour in Django

- DRF endpoints and the Ergast endpoints accept knox tokens and JWTs. An invalid, expired or unverifiable Bearer
  token gets `401` rather than being treated as anonymous, which matches the proxy.
- JWT-authenticated requests are logged with auth method `jwt` and the user id (`X-Jolpica-User-Auth-Method` /
  `X-Jolpica-User-Id` response headers, see `jolpica_api/authentication/middleware.py`).
- Authenticated users, including JWT users, aren't throttled by the Ergast rate limits in Django; the proxy enforces
  per-tier limits.
- Inactive users' tokens are rejected.
