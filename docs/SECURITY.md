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
| **Repudiation** | "I didn't log in / delete that" | `audit_logs` records logins, failures, 2FA, Telegram link/unlink, account deletion, access requests and every superadmin step (role changes, admin logins and failures, unlocks, locks, every admin action), with real client IP and user agent; kept 365 days |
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
| | Becoming admin | No API or page grants the role: only `scripts/admin.sh` on the server. `/admin` needs the superadmin's session + 2FA + a separate admin password + a fresh code. See [Superadmin](#superadmin) |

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
tokens. Codes are created by the superadmin (`/admin/invites`, the bot's `/invite`, or
`scripts/invite.sh` inside the backend container); no other account can create one. The full
code is shown once, at creation; lists show only its first 4 characters. Registration checks the code **before** the email, so someone without an
invite can't find out which emails have accounts (403, not 409). The code is used up in the
same transaction that creates the user, with `UPDATE … WHERE used_at IS NULL`, so two sign-ups
racing with one code can't both succeed. Guessing is limited by Nginx's 10 requests/minute per
IP on `/api/auth/`. The audit log records which invite each account used.

**Access requests** (`/request-access`, public): name, email, reason (≤ 500 characters),
optional Telegram username, language. A hidden honeypot field drops bots silently; 3 requests
per hour per IP (429 after that) and 2 per day per email (silently accepted and dropped). The
answer is always the same `202 {"status": "received"}`, whether or not the email has an
account, so the form can't be used to find accounts. The superadmin sees "has an account" in
`/admin`, never the visitor. Text from requests is HTML-escaped before it goes into the
Telegram message.

## Open registration (v1.1.1)

`REGISTRATION_MODE=open` lets anyone create an account. What that exposes, and what limits it:

| Risk | Mitigation | What remains |
|---|---|---|
| Scripted mass sign-up (spam accounts, resource use) | Cloudflare **Turnstile** on `/register` and `/request-access`, verified **server-side** (secret key, visitor IP, expected action, hostname in production); one token works once. Fails **closed**: if Cloudflare can't be reached, sign-ups get 503, never a pass. The backend refuses to start in production with open sign-up and no secret key; `check_env.py` refuses missing keys and Cloudflare's always-pass test keys | CAPTCHA-solving services and humans paid to sign up still get through, at a cost |
| One source creating many accounts | `SIGNUPS_PER_IP_PER_HOUR` (5) on top of Nginx's 10 requests/minute per IP on `/api/auth/`; every attempt past the CAPTCHA counts, successful or not | Many IPs (botnets, rotating proxies) are only stopped by the global cap |
| A distributed wave | `SIGNUPS_GLOBAL_PER_HOUR` (50): after that **everyone** gets "sign-ups are paused" (429) for the rest of the hour; one `signup_cap_reached` audit event and a Telegram alert | Real users are locked out of sign-up during a wave (by design: availability of sign-up is traded for the rest of the service) |
| Memory exhaustion by password hashing (Argon2, 64 MiB each) | Hashes run one at a time per backend process (synchronously on the event loop; the small profile has one process), so a flood costs CPU and latency, not memory; the sign-up limits bound how many happen | A login/sign-up flood slows everybody's requests on the 2-vCPU server |
| Account enumeration through sign-up | Taken emails get a generic 409 "can't be used to register"; in open mode this does reveal that an address has an account (as on most sites). Login, access requests and password reset never reveal it | Use `invite` mode if enumeration matters more than open sign-up |
| Free data plan terms | Not a technical control: Finnhub's and Massive's free plans are for personal use, and `check_env.py` warns about open sign-up. Check the plans' terms (or upgrade) before opening sign-up ([LAUNCH_CHECKLIST.md](LAUNCH_CHECKLIST.md)) | Your responsibility |
| Superadmin blind to abuse | Instant Telegram messages for each new sign-up (name, email, language), for 5+ failed logins per account or IP in 15 minutes, for admin logins and for the cap; a daily report of new and active users | Messages are rate-limited per kind, so a long attack shows up as one message per cooldown, not one per event |

Invite codes keep working in open mode (a code in the link is still used up and audited), and
switching back to `invite` or `closed` takes effect at the next backend restart.

## Two-factor authentication

TOTP (RFC 6238, 30 s, ±1 step). The secret is encrypted with Fernet. A code can't be reused,
because the last accepted time step is stored. Attempts are limited per MFA token and per
user. There are 10 one-time recovery codes, stored hashed. Disabling 2FA needs the password
and a code.

## Superadmin

One account, the superadmin, can manage invites, access requests and users and see the
service's status. What it protects against, and how:

| Threat | Mitigation |
|---|---|
| Someone makes themselves admin | The role exists only in the database (`users.role`), with a partial unique index so there can be **one**. It is set only with `scripts/admin.sh promote` on the server (needs shell access as `deploy`, i.e. the server already). No API route, form field or bot command can set it (a test checks every route) |
| Stolen login session (cookie, XSS, unlocked laptop) | `/admin` additionally needs a **separate admin password** (Argon2id, own table, ≥ 16 characters, must differ from the login password) **and a current TOTP code** (step-up, replay-protected). The unlock is stored on that server-side session (`sessions.admin_until`), not in a cookie the browser could forge or keep; it lasts a fixed 30 minutes (no sliding) and ends at logout, Lock, or when the session is revoked |
| Stolen login password | 2FA is required for the superadmin; `/admin` refuses without it |
| Guessing the admin password | 5 failures per hour lock `/admin` for an hour (even the right password is refused), audited as `admin_locked`, with a Telegram alert to the superadmin |
| Finding the admin area | For anyone but the superadmin (logged out, normal user, disabled account, bad token) `/admin`, `/admin/*` and `/api/v1/admin/*` answer exactly like an unknown URL: same 404 page, same `{"detail":"Not Found"}`, also for wrong methods and malformed bodies. The page gate is in `proxy.ts` (a rewrite to the 404 page, no redirect to login) and again in the admin layout, server-side. Non-admin attempts are audited (`admin_access_denied`, at most once per 10 minutes per user). The admin nav link is rendered only for the superadmin; robots are told not to index |
| Stolen Telegram account / phone | Admin commands work only from the superadmin's linked Telegram account, and only after `/admin` + a TOTP code (or the admin password, `ADMIN_BOT_UNLOCK=password`). The bot deletes that message immediately and never logs it. 15 minutes, fixed; 3 failures lock it for an hour (audited). Buttons (Approve/Reject) are checked against the unlock on the backend, so an old message's button does nothing once locked. For anyone else the commands behave like unknown commands |
| Abuse of an unlocked session | 60 admin API requests per minute; every action is audited with IP and user agent; the superadmin can't disable their own account. Admin views never contain password hashes, TOTP secrets, recovery codes or Telegram ids |
| Abuse of the bot dashboard (v1.1.1) | `/stats`, `/users`, `/user`, `/audit` and `/broadcast` exist only after the bot unlock above, in the superadmin's linked chat. Every change (Disable, Enable, Revoke sessions, Reset link, Broadcast) needs a second tap on **Confirm**: the backend issues a random one-time token (Redis, 5 minutes, bound to the superadmin's id, consumed with GETDEL) and the button carries only that token, so callback data can't name a user or an action; a forged, replayed, expired or forwarded button gets "expired". All callback data is also matched against strict patterns in the bot and re-checked on the backend. Each action is audited. The dashboard never shows password hashes, secrets or Telegram ids, and `/audit` shows events without their details. Broadcasts: preview first, at most 5 a day, ≤ 1000 characters, sent as escaped plain text only to linked users who haven't opted out (`/notify_off`, Settings) |
| Password reset links (v1.1.1) | Made only by the superadmin from the bot, for one user (never the superadmin). 256-bit random token, only its SHA-256 hash stored; valid 24 hours, single use, a new link cancels the old one; in the URL **fragment** (`#token=`), so it isn't sent to the server in the page request or written to access logs, and the page removes it from the address bar. Using it revokes all of that user's sessions. 10 attempts per IP per hour. Audited (`admin_reset_link_created`, `password_reset`). The superadmin sends the link to the user out of band: anyone who gets the link before it is used can take the account |
| Self-service password reset (v1.2.0) | "Forgot password?" on `/login` and `/forgot` in the bot. The link goes **only to the account's linked Telegram chat**, never to the page that asked, so knowing an email is not enough. The answer is always the same 202 text whether the account exists, is disabled, is the superadmin (who can't use it) or has no Telegram linked: no account enumeration. Limits: 5 requests per IP per hour (429) and 3 per email per hour (silently dropped, so the limit doesn't reveal anything either), on top of Nginx's 10 requests per minute per IP for `/api/auth/`; Turnstile when the keys are set. Token: 256-bit random, only its SHA-256 hash in the database, single use, 15 minutes, a new one cancels the old ones. The link waits in Redis (TTL = its lifetime) until the worker sends it, and is never logged. Every request is audited (`forgot_password_requested`, with the reason when no link was sent); the reset revokes all sessions, is audited with `via`, and alerts the superadmin in Telegram |
| Monitoring as an attack path | No Docker socket is mounted anywhere. Status comes from heartbeats in Redis, the database, `/proc` and a read-only `state/` folder (certificate copy without key, backup summary) |

Not covered: someone with a shell on the server can promote themselves (they can read
`.env.prod` anyway). Admin passwords and codes aren't recoverable by email (there is none):
the fallback is `scripts/admin.sh set-password` on the server.

## Paper trading (v1.2.0)

A simulator with virtual money only: **no real trading, no deposits, no prizes, no real
money, ever.** Nothing is sent to a broker or an exchange, and there is no payment code.

| Threat | Mitigation |
|---|---|
| Mistaking it for real trading | Every surface says so: an amber "Simulation · virtual money" banner on `/paper`, `/paper/orders` and the order ticket, a separate confirmation step that says it again, and every bot and Telegram message ends with "Virtual money only. No real trade was made." The terms and privacy pages describe it |
| Turned on by accident | `PAPER_TRADING_ENABLED` is off by default; `superadmin` lets only you try it; for everyone else the API answers 404 `paper_disabled` and the UI hides it |
| Double orders (double click, retries, a forwarded bot button) | Every web ticket sends a random `client_order_id`, unique per portfolio: a retry returns the first order. Bot orders and resets need **Confirm** on a one-time Redis token (5 minutes, bound to the user, consumed with GETDEL); the button carries only that token, so callback data can't name a symbol, side or amount |
| Racing two orders to overspend | Placing, cancelling, filling and resetting lock the portfolio row (`SELECT … FOR UPDATE`) in one transaction. Buys reserve price × qty × 1.05 + fee in cash; sells reserve the shares. A test checks that cash always equals the sum of the cash ledger |
| Abuse and cost | 50 orders a day, 20 pending, 30 positions, 1,000,000 shares per order, 3 resets per 30 days (the old portfolio is archived, not deleted, and the reset is audited as `paper_reset`); the market data rate limit applies to every paper route. Fills read only the shared quote cache: one provider call per distinct symbol per run at most, never one per order, so the Finnhub budget (shown in `/admin` and `/stats`) isn't used up |
| Stale or manipulated prices | An order fills only during NYSE hours (calendar in the settings, holidays and early closes included), only with a fresh quote newer than the order's fill time, at the quote ± 5 bps; otherwise it waits, and expires after 5 trading days |
| Another user's orders | Every query is scoped to the caller's own active portfolio; order ids from someone else answer 404 |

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
  Users with Telegram linked can reset their password themselves (v1.2.0); for the others the
  superadmin makes a reset link in the bot and sends it by hand. Sign-up doesn't prove that
  the email belongs to the person.
* Someone who controls a user's Telegram account can reset that user's password (as with
  any reset by message). 2FA still protects the login.
* The market holiday calendar for paper trading is a list in the settings (2026–2028): it has
  to be extended once a year (DEPLOY.md "Upgrading to v1.2.0").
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
