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

The proxy compares origins exactly, so the admin only accepts values a browser can actually send: `http` or `https`,
a lowercase hostname (labels of 1-63 `a-z0-9-` characters, no leading or trailing `-`, no trailing dot), `localhost` or
an IPv4 address (IPv6 isn't supported), and an optional port from 1-65535. Default ports (`:443` for https, `:80` for http)
are rejected rather than stripped, because browsers leave them out of the `Origin` header. Run
`python manage.py check_allowed_origins` to list any stored values that break these rules; it exits non-zero if it
finds any.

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
Keep the private key secret. Only Django needs it; the proxy only needs the exported JWKS and `JWT_TOKEN_HEADERS`.

## Proxy integration

The proxy verifies tokens against a **static `proxy/jwks/jwks.json`** served on its loopback listener (`JWT_JWK_URL`
stays pointed there). The `proxy/jwks/` directory, rather than the file, is bind-mounted into Caddy, so the atomic
rename that `export_jwks` does is visible to the running container. It doesn't fetch the JWKS from Django, because the proxy re-fetches the JWKS, unthrottled, for
every token with an unknown `kid`. Export the key set with:
```bash
python manage.py export_jwks path/to/jolpica-f1-deploy/proxy/jwks/jwks.json  # or "-" for stdout
```
The output is identical to `/.well-known/jwks.json`. The command refuses to write an empty key set (which would make
the proxy reject every JWT) unless `--allow-empty` is passed.

The proxy also needs `JWT_TOKEN_HEADERS`: the `|`-joined JOSE header segments (the part of a token before the first
`.`) that Django issues, one per published key, in JWKS order:
```bash
JWT_TOKEN_HEADERS="$(python manage.py export_jwks - --caddy-headers)"
# eyJhbGciOiJSUzI1NiIsImtpZCI6Ii4uLiIsInR5cCI6IkpXVCJ9|eyJhbGciOi...
```
Each segment is the unpadded base64url of `{"alg":"RS256","kid":"<kid>","typ":"JWT"}` as compact JSON with sorted
keys, which is what PyJWT writes, so it's fixed for each key. Like the JWKS export, it refuses an empty output unless
`--allow-empty` is passed, and it writes to a path or `-`.

Caddy rejects a Bearer token with `401` **before caddy-jwt runs** unless its header segment is one of these values. This
is the fix for E2E finding F1 (the unknown-kid deadlock). caddy-jwt refetches the JWKS for every token with an
unknown `kid`, and a flood of such tokens stalls that refetch so that JWT verification blocks for **every** user.
Comparing exact header strings means an unknown `kid`, or any other header, never reaches caddy-jwt.
`test_caddy_header_contract.py` checks that freshly issued tokens (from `POST /auth/jwt/` and from the admin) match the
export. If a PyJWT or simplejwt upgrade changes the header encoding, CI fails, rather than Caddy rejecting every new
token.

The proxy forwards the `Authorization` header unchanged, and Django verifies the token again itself. Django ignores
the proxy's `X-Jolpica-User`/`X-Jolpica-Tier` request headers.

## Key rotation

The deploy repo's root `jwt.md` (jolpica-f1-deploy) owns the full rotation and revocation procedure on the proxy side:
(1) export the JWKS and `JWT_TOKEN_HEADERS`, (2) update the env, (3) restart Caddy. Follow it for every "export and
restart" step below; this section covers the Django-side key changes and their timing.

Every change to the published keys means **re-exporting both** the JWKS (`export_jwks <path>`) and
`JWT_TOKEN_HEADERS` (`export_jwks - --caddy-headers`), then **restarting Caddy**. Caddy reads `JWT_TOKEN_HEADERS`
only at startup, so until it restarts, it rejects tokens signed by a new key before they reach caddy-jwt. Restarting
also drops caddy-jwt's cached JWKS. The proxy caches the JWKS and refreshes it every 15 minutes, so:

1. Generate the new key pair. Add the **new public key** to `JWT_ADDITIONAL_PUBLIC_KEYS` and deploy. Export the JWKS
   and `JWT_TOKEN_HEADERS`, then restart Caddy. Both keys are now published; the old key still signs.
2. Wait **at least 15 minutes** so every proxy has the new key.
3. Make the new key `JWT_PRIVATE_KEY`, and move the **old public key** into `JWT_ADDITIONAL_PUBLIC_KEYS`. Deploy, export
   both again, and restart Caddy. Only the order changes in this step, so the export only reorders the values.
4. Remove the old public key once every token it signed has expired: 1 hour for exchanged tokens, but up to 365 days
   for admin-issued tokens. Removing it sooner revokes those tokens. Export both again and restart Caddy.

**Emergency revocation:** remove the key from both env vars. Export the JWKS and `JWT_TOKEN_HEADERS` again, then
restart Caddy. Django rejects every token signed by that key immediately, and so does the proxy once it has restarted.
Individual tokens can't be revoked.

## Authentication behaviour in Django

- DRF endpoints and the Ergast endpoints accept knox tokens and JWTs. An invalid, expired or unverifiable Bearer
  token gets `401` rather than being treated as anonymous, which matches the proxy.
- The `Bearer` scheme is case-insensitive (`bearer`, `BEARER`) and may be followed by any spaces or tabs, as in the
  proxy. A Bearer header without exactly one token after the scheme gets `401`.
- JWT-authenticated requests are logged with auth method `jwt` and the user id (`X-Jolpica-User-Auth-Method` /
  `X-Jolpica-User-Id` response headers, see `jolpica_api/authentication/middleware.py`).
- Authenticated users, including JWT users, aren't throttled by the Ergast rate limits in Django; the proxy enforces
  per-tier limits.
- Inactive users' tokens are rejected.
