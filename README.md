# Global Investment & Security

A platform for **watching and analysing** stocks (NASDAQ, NYSE, KOSPI, KOSDAQ): a website,
a Telegram bot and, later, a mobile app. It is watch-and-analyse only. There are no
buy/sell, order or brokerage features, and there never will be.

| Folder     | What                                           |
|------------|------------------------------------------------|
| `backend/` | FastAPI API, PostgreSQL/TimescaleDB, Redis     |
| `bot/`     | Telegram bot (later)                           |
| `web/`     | Website (later)                                |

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
```

### Migrations

```bash
cd backend
alembic revision --autogenerate -m "describe change"   # then review the file by hand
alembic upgrade head
alembic downgrade -1
```

## API (v1)

| Method | Path                    | Notes                                              |
|--------|-------------------------|----------------------------------------------------|
| GET    | `/health`               | Liveness                                           |
| POST   | `/api/v1/auth/register` | 201 + user; 409 for a duplicate email; 422 for invalid input |
| POST   | `/api/v1/auth/login`    | Access JWT (15 min) + opaque refresh token (30 days); 429 when rate limited |
| POST   | `/api/v1/auth/refresh`  | Rotates the refresh token; reusing an old one revokes all sessions |
| POST   | `/api/v1/auth/logout`   | Revokes the session, 204                           |
| GET    | `/api/v1/users/me`      | Needs `Authorization: Bearer <access_token>`       |

Errors always look like `{"detail": "..."}`. Validation errors (422) also include an `errors` list.

## Security notes

- Passwords are hashed with Argon2id. Hashes are upgraded on login when the parameters change.
- Refresh tokens are random strings. Only their SHA-256 hash is stored.
- Failed logins are rate limited per (ip + email) and per ip in Redis. Every auth event is written to `audit_logs`.
- With `ENV=production`, the app refuses to start if `JWT_SECRET` is the default or shorter than 32 characters.
- Behind Nginx, run uvicorn with `--proxy-headers --forwarded-allow-ips=<nginx ip>` so the
  real client ip is used (see `app/api/deps.py`).
