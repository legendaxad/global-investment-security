# Global Investment & Security

A platform for **watching and analysing** stocks (NASDAQ, NYSE, KOSPI, KOSDAQ): a website,
a Telegram bot and, later, a mobile app. It is watch-and-analyse only. There are no
buy/sell, order or brokerage features, and there never will be.

| Folder     | What                                       |
| ---------- | ------------------------------------------ |
| `backend/` | FastAPI API, PostgreSQL/TimescaleDB, Redis |
| `bot/`     | Telegram bot (aiogram 3, talks only to the backend) |
| `web/`     | Website (later)                            |

## Quick start (Docker)

```bash
cp .env.example .env
# Edit .env and set at least:
#   POSTGRES_PASSWORD  (and use the same password inside DATABASE_URL)
#   JWT_SECRET         python -c "import secrets; print(secrets.token_urlsafe(48))"
docker compose up --build
```

- Health check: http://localhost:8000/health
- API docs (Swagger UI): http://localhost:8000/docs

The backend container runs `alembic upgrade head` before starting, which creates every table,
turns `price_candles` into a TimescaleDB hypertable and inserts the 4 exchanges.

### Try it with curl

```bash
curl -X POST localhost:8000/api/v1/auth/register -H 'Content-Type: application/json' \
  -d '{"email":"demo@example.com","password":"a-very-long-password","display_name":"Demo"}'

curl -X POST localhost:8000/api/v1/auth/login -H 'Content-Type: application/json' \
  -d '{"email":"demo@example.com","password":"a-very-long-password"}'
# -> {"access_token": "...", "refresh_token": "...", "token_type": "bearer", "expires_in": 900}

curl localhost:8000/api/v1/users/me -H "Authorization: Bearer <access_token>"
```

## Local development (without Docker for the backend)

Requires Python 3.12+. Start only the database and Redis in Docker:

```bash
docker compose up -d db redis
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements-dev.txt
cd backend
# Point the app at localhost instead of the Docker host names:
export DATABASE_URL=postgresql+asyncpg://gis:<password>@localhost:5432/gis
export REDIS_URL=redis://localhost:6379/0
alembic upgrade head
uvicorn app.main:app --reload
```

Settings are read from real environment variables first, then from `.env` (repo root or `backend/`).

### Tests

Tests use in-memory SQLite (a fresh database per test) and fakeredis, so they need no services:

```bash
cd backend && pytest -q
cd bot && pytest -q        # bot tests: own venv, pip install -r requirements-dev.txt
```

### Migrations

```bash
cd backend
alembic revision --autogenerate -m "describe change"   # then review the file by hand
alembic upgrade head
alembic downgrade -1
```

## API (v1)

| Method | Path                                                                   | Notes                                                                       |
| ------ | ---------------------------------------------------------------------- | --------------------------------------------------------------------------- |
| GET    | `/health`                                                              | Liveness                                                                    |
| POST   | `/api/v1/auth/register`                                                | 201 + user; 409 for a duplicate email; 422 for invalid input                |
| POST   | `/api/v1/auth/login`                                                   | Access JWT (15 min) + opaque refresh token (30 days); 429 when rate limited |
| POST   | `/api/v1/auth/refresh`                                                 | Rotates the refresh token; reusing an old one revokes all sessions          |
| POST   | `/api/v1/auth/logout`                                                  | Revokes the session, 204                                                    |
| GET    | `/api/v1/users/me`                                                     | Needs `Authorization: Bearer <access_token>`                                |
| GET    | `/api/v1/stocks/search?q=apple&limit=10`                               | Our stocks table first; Finnhub search if fewer than 3 hits                 |
| GET    | `/api/v1/stocks/{symbol}`                                              | Company profile + key metrics                                               |
| GET    | `/api/v1/stocks/{symbol}/quote`                                        | Quote + `cached`, `stale`, `as_of`                                          |
| GET    | `/api/v1/stocks/{symbol}/candles?range=1M\|3M\|6M\|1Y\|2Y&interval=1d` | Daily candles, oldest first                                                 |
| GET    | `/api/v1/market/overview`                                              | SPY, QQQ, DIA as index proxies                                              |

Market endpoints need a logged-in user, allow 120 requests/min per user, and every response
includes a `disclaimer`. Unknown symbol: 404. Provider busy or down with no cached copy: 503
(with `Retry-After` when rate limited). Provider key missing: 503 "Market data provider not configured".

Errors always look like `{"detail": "..."}`. Validation errors (422) also include an `errors` list.

## Market data (Week 2)

Free tiers only:

| Provider                                             | Used for                                                      | Free limit                       | Our limiter |
| ---------------------------------------------------- | ------------------------------------------------------------- | -------------------------------- | ----------- |
| [Finnhub](https://finnhub.io)                        | quote, search, profile, metrics, US symbol list               | 60 calls/min                     | 50/min      |
| [Massive](https://massive.com) (formerly Polygon.io) | daily bars: `GET /v2/aggs/ticker/{T}/range/1/day/{from}/{to}` | 5 calls/min, end-of-day, 2 years | 4/min       |

Set `FINNHUB_API_KEY` and `MASSIVE_API_KEY` in `.env`. The app starts without them.
The limiter is a sliding window in Redis, shared by every app process and script.

Responses are cached in Redis (`md:v1:<kind>:<key>`): quote 30s, search 1h, profile 24h,
metrics 12h, candles 1h, overview 60s. If a provider fails after the cache expired, the
last known good copy (kept 24h) is returned with `"stale": true`.

```bash
# Inside Docker:
docker compose exec backend python -m app.scripts.load_us_stocks          # 1 Finnhub call
docker compose exec backend python -m app.scripts.backfill_candles --symbols AAPL,MSFT --years 2
```

`load_us_stocks` keeps "Common Stock" and "ETP" listed on Nasdaq (MIC XNAS) or NYSE (XNYS).
Other venues, e.g. NYSE Arca where SPY and DIA list, are skipped and counted.
Candles are stored in `price_candles`. A request fetches only the dates that are missing.

## Watchlists, alerts, notifications and 2FA (Week 3)

| Method | Path | Notes |
|--------|------|-------|
| GET / POST | `/api/v1/watchlists` | List (a first call creates "My Watchlist") / create (max 10) |
| GET / PATCH / DELETE | `/api/v1/watchlists/{id}` | Items with quotes (a failed quote gives `quote: null`) / rename, move / delete |
| POST | `/api/v1/watchlists/{id}/items` | `{symbol}`: must be in `stocks`; max 50; duplicate: 409 |
| DELETE | `/api/v1/watchlists/{id}/items/{symbol}` | Remove |
| PUT | `/api/v1/watchlists/{id}/items/order` | `{symbols: [...]}` |
| GET / POST | `/api/v1/alerts` | `?active=true` / create (max 20 active) |
| PATCH / DELETE | `/api/v1/alerts/{id}` | threshold, cooldown_minutes, is_active |
| GET | `/api/v1/notifications?limit=50&before=<cursor>` | Newest first; pass `next_cursor` as `before` |
| POST | `/api/v1/notifications/{id}/read` | Mark as read |
| POST | `/api/v1/auth/2fa/setup` | Returns `otpauth_uri` (show as QR) and `secret` |
| POST | `/api/v1/auth/2fa/verify` | `{code}`: enables 2FA, returns 10 recovery codes once |
| POST | `/api/v1/auth/2fa/disable` | `{password, code}`: other sessions are logged out |
| POST | `/api/v1/auth/2fa/recovery-codes/regenerate` | `{password, code}` |
| POST | `/api/v1/auth/2fa/login` | `{mfa_token, code}`: step 2 when `/auth/login` returned `mfa_required` |

Another user's watchlist, alert or notification is always 404 (never 403).

**Alert worker.** The `worker` service runs `arq app.workers.settings.WorkerSettings` and checks
every active alert every `ALERT_CHECK_SECONDS`. It fetches one quote per symbol (cache +
limiter), skips stale quotes, respects each alert's cooldown, and writes `notifications`
rows with status `queued` (Telegram delivery is Week 4). Rows are locked with
`FOR UPDATE SKIP LOCKED`, and a Redis lock prevents overlapping runs, so an alert never fires
twice even with several workers.

```bash
docker compose logs -f worker      # one summary line per run
```

**2FA.** Set `TOTP_ENCRYPTION_KEY` (see `.env.example`). With 2FA on, `/auth/login`
returns `{"mfa_required": true, "mfa_token": ...}`, valid for 5 minutes and usable once.
Send it with a 6-digit code or a recovery code to `/auth/2fa/login`.

## Telegram bot (Week 4)

```
phone ──Telegram── bot container ──HTTP (Docker network)──> backend /api/v1/internal/telegram/*
                                                            worker ──sendMessage──> Telegram
```

- The bot (`bot/`) is a thin client: no database, no stored user data. It calls the backend
  with the shared secret `X-Bot-Secret` and the user's `X-Telegram-Id`, and formats replies
  in the user's language (en, uz, ko, ru).
- Setup: create a bot with @BotFather, then set `TELEGRAM_BOT_TOKEN`,
  `TELEGRAM_BOT_USERNAME` and `BOT_API_SECRET` in `.env` (see `.env.example`) and run
  `docker compose up --build`. Without them the bot service exits and stays stopped.
- Linking: `POST /api/v1/auth/telegram/link-code` (logged in) returns a 10-minute, single-use
  code and a `https://t.me/<bot>?start=<code>` deep link. Opening it (or sending `/link CODE`)
  links the account. `DELETE /api/v1/auth/telegram` unlinks.
- Commands: `/price AAPL`, `/market`, `/watchlist`, `/add MSFT`, `/remove MSFT`,
  `/alert AAPL > 200` (also `< 180`, `+5%`, `-5%`), `/alerts`, `/lang uz`, `/unlink`, `/help`.
  Private chats only.
- Delivery: the worker job `send_telegram_notifications` (every `NOTIFY_INTERVAL_SECONDS`)
  sends queued alert notifications. 429: waits `retry_after`. 403 (user blocked the bot):
  marks failed and unlinks. Other errors: retried with backoff, failed after 3 attempts.
  At most `TELEGRAM_MESSAGES_PER_SECOND` (default 20) across all workers.
- Alert text is rendered in the user's language (en, uz, ko, ru) when it is sent, from the
  structured `notifications.data` (symbol, condition, threshold, price, change_pct). `message`
  keeps the English text; older rows without `data` are sent as stored.
- Queued Telegram notifications older than 24 hours (`NOTIFY_MAX_AGE_HOURS`) get status
  `expired`: never sent, still listed by `GET /notifications`.

> **Production (Week 5): Nginx must block `/api/v1/internal/` from the internet**, e.g.
> `location /api/v1/internal/ { return 404; }`. Those routes trust the bot secret and are
> meant for the Docker network only.

## Troubleshooting

- **`role "gis" does not exist` when connecting to localhost:5432 from your Mac:** a
  Homebrew Postgres is also listening on 127.0.0.1:5432 and receives the connection. Stop it
  (`brew services stop postgresql@14`) or change the published port in docker-compose.yml.
  Inside Docker everything uses the `db` host and is unaffected.

## Security notes

- Passwords are hashed with Argon2id. Hashes are upgraded on login when the parameters change.
- Refresh tokens are random strings. Only their SHA-256 hash is stored.
- Failed logins are rate limited per (ip + email) and per ip in Redis. Every auth event is written to `audit_logs`.
- With `ENV=production`, the app refuses to start if `JWT_SECRET` is the default or shorter than 32 characters.
- Behind Nginx, run uvicorn with `--proxy-headers --forwarded-allow-ips=<nginx ip>` so the
  real client ip is used (see `app/api/deps.py`).
- The Telegram internal API (`/api/v1/internal/telegram/*`) accepts only `X-Bot-Secret`
  (compared in constant time), never user tokens, and is rate limited per telegram_id.
  It must not be reachable from the internet (block it in Nginx).
- `TELEGRAM_BOT_TOKEN` and `BOT_API_SECRET` are masked in all logs (the Bot API puts the
  token in the URL path, which httpx logs).

## Website (web/, Week 5)

Next.js 16 (App Router, TypeScript strict, Tailwind 4), served on **http://localhost:3000**.
Watch and analyse only: there are no buy/sell, order or brokerage features anywhere.

```bash
docker compose up -d --build      # web on :3000 (depends on a healthy backend)
cd web && npm ci                  # npm (pnpm is not installed)
npm test                          # unit tests (vitest)
npm run test:e2e                  # end-to-end (Playwright) against the running stack
npm run dev                       # local dev server; uses web/.env.example values
```

### Security design (BFF)
- The browser never sees a token. Next.js route handlers call the backend server-side
  (`BACKEND_URL`) and keep tokens in **httpOnly, SameSite=Lax** cookies (Secure when
  `COOKIE_SECURE=true`): `gis_at` (access, Path=/, lifetime of the access token),
  `gis_rt` (refresh, **Path=/api**: pages and assets never receive it), `gis_sess`
  (a marker without a secret), `gis_mfa` (2FA step, Path=/api/auth/2fa, 5 minutes).
- `/api/bff/*` forwards only an explicit allowlist of backend routes (method + path).
  `/api/v1/internal/*`, and the token routes (login, refresh, logout, 2FA login), are never
  reachable through it.
- On a 401 the proxy refreshes **once** and retries **once**. Concurrent requests share one
  refresh (an in-process lock per refresh token, with results remembered for 60 s), because
  the backend revokes every session when a refresh token is reused. A rejected refresh clears
  all cookies and the browser goes to `/login`.
- CSRF: every POST/PUT/PATCH/DELETE route handler requires `Origin == NEXT_PUBLIC_SITE_URL`
  (403 otherwise).
- `web/proxy.ts` (Next 16's name for `middleware.ts`) sends logged-out visitors of app pages
  to `/login?next=…` (relative paths only: no open redirects) and sets a per-request **CSP
  nonce** (`script-src 'self' 'nonce-…' 'strict-dynamic'`, no `unsafe-eval` in production;
  images only from `'self'`, `data:`, `blob:` and the Finnhub logo hosts). HSTS and
  `upgrade-insecure-requests` only with `COOKIE_SECURE=true`. Static headers: X-Frame-Options
  DENY, nosniff, Referrer-Policy strict-origin-when-cross-origin, a minimal Permissions-Policy.
- The web container gets only its own five settings, not the backend's `.env` secrets.

### Production notes (Week 6)
- Only the web (behind Nginx, HTTPS) should be public. **Stop publishing the backend port
  8000** (and 5432/6379); Nginx must block `/api/v1/internal`.
- Set `COOKIE_SECURE=true` and `NEXT_PUBLIC_SITE_URL=https://<your domain>`.
- Client IPs for login rate limiting: the backend sees the web container as the client.
  Behind Nginx, have it **overwrite** `X-Forwarded-For` with `$remote_addr`, set
  `TRUST_PROXY_HEADERS=true` on web, and run uvicorn with `--proxy-headers
  --forwarded-allow-ips=<web container ip>`. Until then every failed login counts against
  one shared IP (fine locally, not in production).
