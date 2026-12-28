# Global Investment & Security

A platform for **watching and analysing** stocks (NASDAQ, NYSE, KOSPI, KOSDAQ): a website,
a Telegram bot and, later, a mobile app. It is watch-and-analyse only. There are no
buy/sell, order or brokerage features, and there never will be.

| Folder     | What                                       |
| ---------- | ------------------------------------------ |
| `backend/` | FastAPI API + arq worker, PostgreSQL/TimescaleDB, Redis |
| `bot/`     | Telegram bot (aiogram 3, talks only to the backend) |
| `web/`     | Website: Next.js with a BFF (the browser never sees a token) |
| `nginx/`   | Production reverse proxy (TLS, rate limits, the only public entry) |
| `scripts/` | Ops: env check, deploy, backup/restore, certificates |
| `docs/`    | [DEPLOY.md](docs/DEPLOY.md) · [SECURITY.md](docs/SECURITY.md) · [LAUNCH_CHECKLIST.md](docs/LAUNCH_CHECKLIST.md) |

| Dashboard | Stock page | Phone |
|---|---|---|
| ![Dashboard](docs/screenshots/dashboard.png) | ![Stock page](docs/screenshots/stock.png) | ![Stock page on a phone](docs/screenshots/stock-phone.png) |

## Features

- **Market data:** search US stocks/ETFs, delayed quotes, 1M–2Y candlestick charts, key
  metrics and company profile (Finnhub + Massive, cached in Redis with rate limiting).
- **Watchlists** (up to 10 × 50 symbols), **price and % change alerts** with cooldowns,
  checked by a worker, delivered **in-app and on Telegram**.
- **Accounts:** register/login (open, **invite-only** or closed: `REGISTRATION_MODE`), TOTP **2FA** with recovery codes, sessions with rotating
  refresh tokens, profile language (en, uz, ko, ru) and timezone, **delete my account**.
- **Telegram bot:** a button menu and stock cards after linking the account with a one-time
  code. Type a company or symbol to open its card (price, small chart, ranges, key numbers),
  set alerts and practise trades by button, and see movers, news, the earnings and dividend
  calendar, your activity and settings. `/ask` talks to the website's AI assistant. In English,
  Uzbek, Korean and Russian; every command still works.
- **Superadmin (v1.1):** one account, promoted only on the server, manages invites (links
  with Copy/Share/QR), access requests from the public `/request-access` form, users
  (disable, end sessions) and the audit log, and sees a live status dashboard at `/admin`,
  behind a separate admin password + 2FA. The same from Telegram (`/admin`, then a code),
  plus alerts when something needs attention. Everyone else gets a 404 there.
- **Open sign-up, safely (v1.1.1):** Cloudflare Turnstile on sign-up and access requests
  (checked server-side), 5 sign-ups per IP and 50 site-wide per hour, with an alert when the
  cap is hit.
- **Bot dashboard (v1.1.1):** the superadmin gets instant Telegram messages (new sign-ups,
  admin logins, repeated failed logins, the sign-up cap) and a daily report at 09:00 KST, and
  after `/admin` gets a button panel and can use `/stats`, `/users`, `/user <email>` (Disable, Enable, Revoke
  sessions, Reset link; each confirmed and audited), `/audit` and `/broadcast <text>`. Users
  can turn announcements off with `/notify_off` or in Settings.
- **Security:** BFF with httpOnly cookies, CSRF Origin check, nonce CSP, per-IP and
  per-account rate limits, audit log, encrypted 2FA secrets. See [SECURITY.md](docs/SECURITY.md).
- **Paper trading (v1.2.0):** practise with $100,000 of virtual money: market orders for
  whole US shares, filled 15 minutes later during NYSE hours at the cached quote with a 0.1 %
  fee (min $1) and 5 bps slippage; positions, average cost, realized/unrealized P&L, an order
  history and 3 resets per 30 days. On the website (`/paper`, an order ticket on each stock
  page) and in the bot (`/paper`, `/buy AAPL 10`, `/sell`, `/orders`, `/cancel`, `/reset`),
  behind `PAPER_TRADING_ENABLED` (off / superadmin / on).
- **Forgot password (v1.2.0):** "Forgot password?" on `/login` (and `/forgot` in the bot)
  sends a one-time, 15-minute reset link to the account's linked Telegram chat. The page
  answers the same whether or not the email has an account.
- **Dividend tracker (v1.4.0):** a `/dividends` page with the yearly and monthly dividend income
  of the paper holdings, average yield and yield on cost, upcoming ex-dividend and pay dates for
  held and watched stocks (30/60/90 days) and a per-holding table; a dividend card with a
  five-year history chart on each stock page ("No dividend" for stocks and funds that pay none);
  and an opt-in Telegram reminder the evening before an ex-dividend date (Settings, off by default).
- **No real trading. Virtual-money simulator only. No deposits, no prizes, no real money, ever.**

## Architecture

```mermaid
flowchart LR
  user([Browser]) -- HTTPS --> nginx[Nginx<br/>TLS, rate limits]
  tg([Telegram]) -- webhook, optional --> nginx
  nginx -- "/" --> web[web<br/>Next.js + BFF]
  nginx -- /telegram/webhook/… --> bot[bot<br/>aiogram]
  web -- "/api/v1 (X-Forwarded-For)" --> backend[backend<br/>FastAPI]
  bot -- "/api/v1/internal (X-Bot-Secret)" --> backend
  bot -- polling --> tg
  worker[worker<br/>arq: alerts, Telegram, purge] --> db
  backend --> db[(PostgreSQL<br/>TimescaleDB)]
  backend --> redis[(Redis<br/>cache, limits, jobs)]
  worker --> redis
  backend -- quotes, candles --> providers([Finnhub / Massive])
  worker -- sendMessage --> tg
```

In production only Nginx publishes ports; the database and Redis sit on an internal network
with no internet access (see `docker-compose.prod.yml`).

```mermaid
erDiagram
  users ||--o{ sessions : "logs in"
  users ||--o{ watchlists : owns
  users ||--o{ alerts : sets
  users ||--o{ notifications : receives
  users ||--o{ user_recovery_codes : "2FA backup"
  users |o--o{ audit_logs : "actor (nullable)"
  sessions |o--o{ audit_logs : "during"
  watchlists ||--o{ watchlist_items : contains
  stocks ||--o{ watchlist_items : "listed in"
  stocks ||--o{ alerts : "watched by"
  stocks ||--o{ price_candles : "hypertable"
  exchanges ||--o{ stocks : lists
  alerts |o--o{ notifications : triggers

  users {
    uuid id PK
    string email UK
    string password_hash
    bytes totp_secret_enc
    bigint telegram_id UK
    timestamptz deleted_at
  }
  sessions {
    uuid id PK
    uuid user_id FK
    string refresh_token_hash
    timestamptz revoked_at
  }
  watchlists {
    uuid id PK
    uuid user_id FK
    string name
  }
  watchlist_items {
    uuid watchlist_id PK
    int stock_id PK
    int sort_order
  }
  alerts {
    uuid id PK
    uuid user_id FK
    int stock_id FK
    enum condition
    numeric threshold
    int cooldown_minutes
  }
  notifications {
    bigint id PK
    uuid user_id FK
    uuid alert_id FK
    enum channel
    enum status
    jsonb data
  }
  stocks {
    int id PK
    smallint exchange_id FK
    string symbol
    string name
  }
  exchanges {
    smallint id PK
    string code UK
  }
  price_candles {
    int stock_id PK
    enum interval PK
    timestamptz ts PK
    numeric close
    bigint volume
  }
  audit_logs {
    bigint id PK
    uuid user_id FK
    enum event
    string ip
  }
  user_recovery_codes {
    uuid id PK
    uuid user_id FK
    string code_hash
  }
```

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

Backend tests use in-memory SQLite (a fresh database per test) and fakeredis, so they need
no services. CI also runs them on TimescaleDB + Redis (`TEST_DATABASE_URL`/`TEST_REDIS_URL`,
see `backend/tests/conftest.py`), plus `alembic upgrade head` and `alembic check`.

```bash
cd backend && pytest -q                      # backend
cd bot && pytest -q                          # bot (own venv: pip install -r requirements-dev.txt)
pytest -q -p no:cacheprovider scripts/tests  # check_env.py and the deploy/certificate scripts (fake docker/ssh)
cd web && npm run lint && npm run typecheck && npm test   # web unit tests
cd web && npm run test:e2e                   # Playwright against a running stack (docker compose up)
                                             # (admin.spec.ts promotes its own test account with `docker compose exec`:
                                             #  on your dev stack it takes the superadmin role, then demotes it)
TRUST_PROXY_HEADERS=true docker compose up -d && E2E_TRUSTED_PROXY=1 npm run test:e2e   # + the client-IP test
```

CI (`.github/workflows/ci.yml`) runs all of these plus pip-audit, `npm audit` and gitleaks.
A `v*` tag builds multi-arch images to GHCR (`release.yml`); deploying is
`scripts/deploy.sh <tag>` or the manual Deploy workflow. See [docs/DEPLOY.md](docs/DEPLOY.md).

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
| GET    | `/api/v1/auth/registration`                                            | `{"mode": "open" \| "invite" \| "closed"}` for the sign-up page            |
| POST   | `/api/v1/auth/register`                                                | 201 + user; 409 for a duplicate email; 422 for invalid input; 403 when closed or without a valid `invite_code`; 400 `captcha_failed` / 503 `captcha_unavailable` when Turnstile is on (`captcha_token`); 429 per IP or `signups_paused` |
| POST   | `/api/v1/auth/password-reset`                                          | `{token, password}` from a reset link the superadmin made in the bot; 204, ends all sessions; 400 `reset_invalid` |
| POST   | `/api/v1/auth/login`                                                   | Access JWT (15 min) + opaque refresh token (30 days); 429 when rate limited |
| POST   | `/api/v1/auth/refresh`                                                 | Rotates the refresh token; reusing an old one revokes all sessions          |
| POST   | `/api/v1/auth/logout`                                                  | Revokes the session, 204                                                    |
| GET    | `/api/v1/users/me`                                                     | Needs `Authorization: Bearer <access_token>`                                |
| GET    | `/api/v1/stocks/search?q=apple&limit=10`                               | Our stocks table first; Finnhub search if fewer than 3 hits                 |
| GET    | `/api/v1/stocks/{symbol}`                                              | Company profile + key metrics                                               |
| GET    | `/api/v1/stocks/{symbol}/quote`                                        | Quote + `cached`, `stale`, `as_of`                                          |
| GET    | `/api/v1/stocks/{symbol}/candles?range=1M\|3M\|6M\|1Y\|2Y&interval=1d` | Daily candles, oldest first                                                 |
| GET    | `/api/v1/market/overview`                                              | SPY, QQQ, DIA as index proxies                                              |
| GET    | `/api/v1/dividends/portfolio`                                          | Paper holdings: annual income, yield on price and on cost, next ex/pay dates, totals; `pending` = holdings without data yet |
| GET    | `/api/v1/dividends/upcoming?days=30`                                   | Declared ex/pay dates (1–90 days) for held and watched stocks, soonest first |
| GET    | `/api/v1/dividends/{symbol}`                                           | Five years of dividends plus stats; `summary.pays_dividend: false` when none |
| POST   | `/api/v1/assistant/chat`                                               | AI market assistant (needs `ANTHROPIC_API_KEY`); `GET /assistant/status` says if it is on and what is left today |
| GET, PUT | `/api/v1/community/me`                                               | Your community nickname and what your public profile shows (all off by default) |
| GET    | `/api/v1/community/users/{nickname}`                                   | A public profile (404 when private); also `/posts`, and PUT/DELETE `/follow` |
| GET, POST | `/api/v1/community/stocks/{symbol}/posts`                           | The discussion on a stock; comments: `/community/posts/{id}/comments`       |
| GET    | `/api/v1/community/feed?scope=following\|everyone`                     | Newest posts                                                                |
| POST   | `/api/v1/access-requests`                                              | Public "request access" form: always 202 `{"status": "received"}`; 3/hour per IP; `captcha_token` when Turnstile is on |
| *      | `/api/v1/admin/*`                                                      | Superadmin only (session, status, invites, requests, users, community reports, audit); a plain 404 for everyone else. Not in the OpenAPI schema. See docs/SECURITY.md "Superadmin" |

Market endpoints need a logged-in user, allow 120 requests/min per user, and every response
includes a `disclaimer`. Unknown symbol: 404. Provider busy or down with no cached copy: 503
(with `Retry-After` when rate limited). Provider key missing: 503 "Market data provider not configured".

Errors always look like `{"detail": "..."}`. Validation errors (422) also include an `errors` list.

## Market data (Week 2)

Free tiers only:

| Provider                                             | Used for                                                      | Free limit                       | Our limiter |
| ---------------------------------------------------- | ------------------------------------------------------------- | -------------------------------- | ----------- |
| [Finnhub](https://finnhub.io)                        | quote, search, profile, metrics, US symbol list               | 60 calls/min                     | 50/min      |
| [Massive](https://massive.com) (formerly Polygon.io) | daily bars: `GET /v2/aggs/ticker/{T}/range/1/day/{from}/{to}`; dividends: `GET /v3/reference/dividends` | 5 calls/min, end-of-day, 2 years | 4/min       |

Set `FINNHUB_API_KEY` and `MASSIVE_API_KEY` in `.env`. The app starts without them.
The limiter is a sliding window in Redis, shared by every app process and script.

Responses are cached in Redis (`md:v1:<kind>:<key>`): quote 30s, search 1h, profile 24h,
metrics 12h, candles 1h, overview 60s, dividends 12h. If a provider fails after the cache expired, the
last known good copy (kept 24h) is returned with `"stale": true`.

Dividends: Finnhub's `/stock/dividend` endpoints are premium (HTTP 403 on the free plan), so ex/pay
dates, amounts and frequency come from Massive, and Finnhub `/stock/metric` adds the 5-year growth
and payout ratio (and stands in, without dates, when Massive is unavailable). Massive's budget is
small and shared with candles, so a dividends request fetches at most 3 uncached symbols; the rest
show as pending and the page refreshes itself a minute later. The hourly `dividend_reminders` job
warms the cache 3 symbols at a time for users who turned the reminder on.

```bash
# Inside Docker:
docker compose exec backend python -m app.scripts.load_us_stocks          # 1 Finnhub call
docker compose exec backend python -m app.scripts.backfill_candles --symbols AAPL,MSFT --years 2
```

`load_us_stocks` keeps "Common Stock" and "ETP" listed on Nasdaq (MIC XNAS) or the NYSE group:
NYSE (XNYS), NYSE Arca (ARCX, where most ETFs such as SPY and DIA list) and NYSE American (XASE),
all stored as NYSE.
Other venues (Cboe, OTC, ...) are skipped and counted.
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
- Commands: `/menu`, `/price AAPL`, `/market`, `/movers`, `/news`, `/calendar`, `/watchlist`,
  `/add MSFT`, `/remove MSFT`, `/alert AAPL > 200` (also `< 180`, `+5%`, `-5%`), `/alerts`,
  `/activity`, `/ask`, `/settings`, `/lang uz`, `/notify_off`, `/notify_on` (announcements),
  `/unlink`, `/help`, and the paper trading ones. Private chats only.
- Screens: each button is one call to `internal_telegram_screens.py` and one edited message.
  Plain text is an alert (`AAPL > 200`), a question while the AI chat is open, or a search.
  AI questions use the website's rules and daily allowance; the last turns are kept in the
  bot's memory only, for 15 minutes.
- Limits: the backend allows `BOT_REQUESTS_PER_MINUTE` per person; the bot itself drops more
  than 25 updates in 10 seconds from one person and a second tap on a button still being handled.
- Adding a text: put the key in all four files of `bot/app/i18n/` (`tests/test_i18n.py` checks).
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
No real trading: the only orders are paper-trading orders with virtual money (no deposits,
no prizes, no real money, ever), and nothing is ever sent to a broker or an exchange.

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

### Production

Production runs `docker-compose.prod.yml` behind Nginx: HTTPS only, the backend and data
stores unreachable from the internet, client IPs passed through a validated chain
(Nginx → `X-Real-IP` → BFF → `X-Forwarded-For` → backend, trusted only from the web
container's fixed address). On a 1 GB server, `STACK_SIZE=small` adds
`docker-compose.small.yml`, which fits the stack in about 350–500 MB (measured). Sign-up is
invite-only in production by default (`REGISTRATION_MODE=invite`, codes from `/admin`, the
bot or `scripts/invite.sh`). `REGISTRATION_MODE=open` needs the Turnstile keys (DEPLOY.md
section 15); check the market data plans' terms before using it.
Superadmin setup: `scripts/admin.sh promote --email …` and `scripts/admin.sh set-password` on
the server (DEPLOY.md section 13).
Setup, backups, monitoring and rollback: [docs/DEPLOY.md](docs/DEPLOY.md).
Threat model: [docs/SECURITY.md](docs/SECURITY.md). Before launch: [docs/LAUNCH_CHECKLIST.md](docs/LAUNCH_CHECKLIST.md).
