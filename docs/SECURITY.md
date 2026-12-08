# Security

Global Investment & Security is **watch-and-analyse only**: no orders, no brokerage links,
no payment data. What it protects is user accounts (email, password hash, 2FA secret,
Telegram link), user data (watchlists, alerts, notifications) and the service's own
secrets (provider API keys, bot token, signing keys).

Report a vulnerability privately to the address in `CONTACT_EMAIL` (shown on `/privacy`),
not in a public issue.

## Architecture and trust boundaries

```
Internet ──443──▶ Nginx ──edge──▶ web (Next.js BFF) ──app──▶ backend (FastAPI) ──data──▶ PostgreSQL / Redis
                    │                                          ▲      worker (arq) ───data──┘
                    └──edge──▶ bot (webhook mode) ───app───────┘
```

| Boundary | Who is on each side | Control |
|---|---|---|
| Internet → Nginx | anyone → us | TLS 1.2/1.3, HSTS, per-IP rate limits, unknown hosts refused at the TLS handshake |
| Nginx → web | proxy → BFF | only `/` and `/api/auth`, `/api/bff/*`; `/api/v1/*` returns 404 |
| browser → BFF | user's JS → server | httpOnly cookies only, CSRF Origin check, path allowlist |
| web/bot → backend | internal network `app` | backend not published; XFF trusted from 172.30.1.10/32 only; bot routes need `X-Bot-Secret` |
| backend/worker → db/redis | network `data` (`internal: true`) | no internet, no host ports, Redis password |

## STRIDE

| Threat | Example | Mitigation |
|---|---|---|
| **Spoofing** | Stolen password | Argon2id hashes; per-(ip+email) and per-ip failed-login limits; Nginx `limit_req` 10/min on `/api/auth/*`; optional TOTP 2FA with replay protection and one-time recovery codes |
| | Faking another client's IP to dodge limits | Nginx **replaces** `X-Real-IP`/`X-Forwarded-For`; the BFF reads only `X-Real-IP`; the backend trusts XFF only from the web container's /32 (see "Client IP chain") |
| | Calling the bot's internal API | `/api/v1/internal/*` is 404 at Nginx, unreachable from outside the Docker network, and requires a 32+ char `X-Bot-Secret` compared in constant time; normal user tokens are rejected there |
| | Fake Telegram updates (webhook) | Random secret path + `X-Telegram-Bot-Api-Secret-Token` compared in constant time |
| **Tampering** | CSRF on state-changing requests | BFF requires `Origin == NEXT_PUBLIC_SITE_URL` on POST/PUT/PATCH/DELETE; SameSite=Lax cookies |
| | Injected script (XSS) | React escaping; CSP with per-request nonce + `strict-dynamic`, no `unsafe-eval` in production; `X-Frame-Options: DENY` |
| | SQL injection | SQLAlchemy bound parameters only |
| | Tampered images | Images built by GitHub Actions from tagged commits, pushed to GHCR with provenance + SBOM |
| **Repudiation** | "I didn't log in / delete that" | `audit_logs` records logins, failures, 2FA, Telegram link/unlink, account deletion, with real client IP and user agent; kept 365 days |
| **Information disclosure** | Tokens readable by JS | Access/refresh tokens live only in httpOnly cookies set by the BFF; never in localStorage, URLs or JSON the browser sees |
| | Secrets in logs | Redacting log filter (API keys, tokens); Nginx logs have no query strings, referers or cookies, and the webhook path is masked; Sentry scrubs passwords, tokens, cookies, Authorization, request bodies and query strings |
| | Health endpoint leaks | `/api/health` returns only `ok`/`degraded` |
| | Backups leak | Encrypted with age to a public key; the private key is not on the server; off-site copy |
| | 2FA secrets in a DB dump | Encrypted at rest with Fernet (`TOTP_ENCRYPTION_KEY`, kept outside the DB) |
| **Denial of service** | Login floods, scrapers | Nginx `limit_req`/`limit_conn`, backend per-user market-data limit, provider rate limiter with cache + last-known-good |
| | Big request bodies | Nginx `client_max_body_size 256k`, BFF caps bodies at 64 KB |
| | Redis full | `noeviction` (queued jobs are never silently dropped) + monitoring (`scripts/redis_memory.sh`) |
| **Elevation of privilege** | Container escape impact | All app containers run as non-root users; only Nginx publishes ports; DB/Redis on an internal network |
| | Bot as a stepping stone | Bot has no DB/Redis access and no backend secrets beyond `BOT_API_SECRET`; its backend calls are limited per `telegram_id` |

## Client IP chain

Login rate limits and the audit log need the real client address.

1. **Nginx** sets `X-Real-IP $remote_addr` and `X-Forwarded-For $remote_addr`. Both are
   *replaced*, never appended to, so anything the client sent is discarded.
2. **The BFF** (`web/lib/server/backend.ts`) reads **only** `X-Real-IP`, and only when
   `TRUST_PROXY_HEADERS=true`. It validates the format and forwards it to the backend as
   a single-entry `X-Forwarded-For`, on every call, including login, 2FA and refresh, along
   with the User-Agent. A client-supplied `X-Forwarded-For` is never used.
3. **The backend** (`backend/app/core/client_ip.py`) uses `X-Forwarded-For` only when
   `TRUST_PROXY_HEADERS=true` **and** the TCP peer is in `TRUSTED_PROXY_CIDRS`. In production
   that is `172.30.1.10/32`, the web container's fixed address. Invalid values fall back to
   the peer. uvicorn runs with `--no-proxy-headers`, so this is the only place the header is read.
   We chose an explicit check over uvicorn's `--forwarded-allow-ips` because it is a few
   lines that can be unit-tested and logged, and it keeps a single source of truth.

Tests: `backend/tests/test_client_ip.py`, `web/tests/unit/bff.test.ts`,
`web/e2e/client-ip.spec.ts`. The production check in docs/DEPLOY.md exercises it end to end.

Caveat: Docker on Linux keeps the client's source address for published IPv4 ports. If
IPv6 clients show up as the Docker gateway address, set `"userland-proxy": false` (and
enable IPv6 for the daemon) as described in DEPLOY.md.

## Tokens, cookies and sessions

| Cookie | Content | Path | Lifetime |
|---|---|---|---|
| `gis_at` | access JWT (HS256, 15 min) | `/` | 15 min |
| `gis_rt` | refresh token (opaque, rotated on every use) | `/api` | 30 days |
| `gis_sess` | marker "1" for page gating | `/` | 30 days |
| `gis_mfa` | short MFA token between password and code | `/api/auth/2fa` | ≤ 5 min |

All are `httpOnly`, `SameSite=Lax`, and `Secure` in production (`COOKIE_SECURE=true`).
Refresh tokens are stored hashed in `sessions`. Reusing a rotated refresh token revokes
every session of that user. Logout revokes the session server-side. Deleting an account
revokes all sessions.

## Sign-up and invite codes

`REGISTRATION_MODE` is `invite` by default in production (`open` in development), `closed`
refuses everyone. An invite code is 16 characters from a 30-letter alphabet (about 78 bits),
single-use, and expires (14 days by default). Only its SHA-256 hash is stored, like refresh
tokens. Codes are created by the admin script inside the backend container (`scripts/invite.sh`),
never over the API. Registration checks the code **before** the email, so someone without an
invite can't find out which emails have accounts (403, not 409). The code is used up in the
same transaction that creates the user, with `UPDATE … WHERE used_at IS NULL`, so two sign-ups
racing with one code can't both succeed. Guessing is limited by Nginx's 10 requests/minute per
IP on `/api/auth/`. The audit log records which invite each account used.

## Two-factor authentication

TOTP (RFC 6238, 30 s, ±1 step). The secret is encrypted with Fernet. A code can't be reused,
because the last accepted time step is stored. Attempts are limited per MFA token and per
user. There are 10 one-time recovery codes, stored hashed. Disabling 2FA needs the password
and a code.

## Secrets

* They live only in `.env.prod` on the server (`chmod 600`, checked by `scripts/check_env.py`,
  which also refuses weak, placeholder or reused values). Nothing secret is in the repo or the images.
* The web container gets none of the backend's secrets; the bot gets only its token and
  `BOT_API_SECRET`.
* GitHub holds only deploy access (SSH key) and, optionally, e2e provider keys. Images
  are pushed with the built-in `GITHUB_TOKEN`.
* gitleaks scans the whole Git history in CI (`.gitleaksignore` lists the known fake test keys
  by fingerprint).
* Rotation: see DEPLOY.md "Rotating secrets". Changing `JWT_SECRET` logs everyone out.
  Changing `TOTP_ENCRYPTION_KEY` breaks existing 2FA (users need recovery codes), so back it up.

## Account deletion and retention

Settings → "Delete my account" needs the password, plus a 2FA code if 2FA is on. The
account is soft-deleted: the email is replaced, and the name, password hash and 2FA secret
are cleared. Watchlists, alerts, notifications and recovery codes are deleted, all sessions
are revoked and Telegram is unlinked. A daily job (03:30) purges audit logs after 365 days
and dead sessions after 30 days. Backups roll over within 7 daily and 4 weekly copies, so
deleted data leaves them within about 5 weeks (stated on `/privacy`).

## Known limitations

* No email verification or password-reset-by-email yet (needs an email provider: Part B).
* Each deploy restarts the web container for a few seconds (no blue/green yet).
* Rate limits are per IP address, so users behind a shared address (CGNAT, offices) share them.
* The CSP allows `style-src 'unsafe-inline'` (Tailwind/runtime styles).
* Brotli isn't enabled: the official Nginx image doesn't ship the module. gzip is on.
* OCSP stapling is off on purpose, because Let's Encrypt no longer runs OCSP (see `nginx/snippets/tls.conf`).
* There is no WAF and no DDoS protection beyond Nginx limits. A CDN or proxy in front (e.g.
  Cloudflare) would need its IP ranges added as trusted at the Nginx layer (`real_ip`), which
  is not configured.
* A server compromise exposes the live database and `.env.prod`. Backups stay safe (encrypted
  to a key that isn't on the server).
