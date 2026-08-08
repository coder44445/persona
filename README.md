# Persona Service

Owns **display name, avatar, bio, and preferences** for every platform user.  
Other services (Game, Chat, Dashboard, ...) call this service to display user identity — they never maintain their own copy.


---

## Quick Start (Docker)

No local Python installation needed — everything runs in the container.

```bash
# 1. Copy env template
cp .env.example .env
# Edit .env if you need to change SERVICE_API_KEY etc.

# 2. Build and start (Postgres 16 + Redis 7 + app on port 8001)
docker compose up --build

# 3. Confirm it's healthy
curl http://localhost:8001/healthz
```

The `entrypoint.sh` automatically runs `alembic upgrade head` before Uvicorn starts.

---

## Development (Local)

Requires Python ≥ 3.11 and [`uv`](https://docs.astral.sh/uv/).

```bash
# Install all deps (runtime + dev) from the lockfile — creates .venv
uv sync

# Copy and edit env
cp .env.example .env

# Run locally (needs a running Postgres + Redis, e.g. from Docker Compose)
uv run uvicorn app.main:app --reload --port 8001
```

---

## Running Tests

Tests **do not require a database or Redis** — the service and auth layers are mocked.

```bash
# In the Docker container
docker compose exec persona-app uv run pytest tests/ -v

# Or locally after `uv sync`
DATABASE_URL="postgresql+asyncpg://x:x@localhost/x" REDIS_URL="redis://localhost:6379/0" \
  uv run pytest tests/ -v
```

---

## API Overview

| Method | Path | Auth | Description |
|---|---|---|---|
| `POST` | `/personas` | token | Create own persona (idempotent) |
| `GET` | `/personas/{user_id}` | token | Fetch public fields |
| `PATCH` | `/personas/{user_id}` | self or admin | Update display name / avatar / bio |
| `DELETE` | `/personas/{user_id}` | self or admin | Remove persona |
| `GET` | `/personas/batch?ids=...` | token | Bulk fetch (≤100 IDs) |
| `GET` | `/personas/{user_id}/preferences` | self only | Fetch private preferences |
| `PATCH` | `/personas/{user_id}/preferences` | self only | Update preferences |

### Auth Headers (MVP mode — `PLATFORM_AUTH_ENABLED=false`)

```http
X-Service-Token: <SERVICE_API_KEY>
X-User-Id: <uuid>
X-User-Roles: platform_admin   # optional, comma-separated
```

### Auth Headers (Full JWT mode — `PLATFORM_AUTH_ENABLED=true`)

```http
Authorization: Bearer <access_token>
```

---

## Configuration

| Env var | Default | Description |
|---|---|---|
| `DATABASE_URL` | — | PostgreSQL asyncpg URL |
| `REDIS_URL` | — | Redis URL for denylist |
| `PLATFORM_AUTH_ENABLED` | `false` | `true` enables JWT verification |
| `SERVICE_API_KEY` | `change-me-in-production` | Shared secret for MVP mode |
| `JWKS_URL` | `""` | Identity's JWKS endpoint (required when JWT mode on) |
| `JWT_ISSUER` | `""` | Expected `iss` claim |
| `JWT_AUDIENCE` | `persona-service` | Expected `aud` claim |
| `BATCH_MAX_IDS` | `100` | Max IDs in a single `/personas/batch` call |
| `ENVIRONMENT` | `development` | `development` / `staging` / `production` |
| `DEBUG` | `false` | Enables SQL echo and verbose logging |

---

## Migrations

```bash
# Inside the container
docker compose exec persona-app alembic upgrade head

# Or locally
uv run alembic upgrade head

# Generate a new migration after model changes
uv run alembic revision --autogenerate -m "describe change"
```

---

## Architecture Notes

- **No FK to Identity DB** — `user_id` is a trusted UUID from the verified token; no cross-database FK constraints (see spec §3.1).
- **Dedicated Redis** — not shared with other services; denylist keys must not be evicted under memory pressure.  `appendonly yes` ensures revocations survive restarts.
- **Audit log** — every PATCH writes one row per changed field to `persona_audit_log`.
- **Batch endpoint** — registered before `/{user_id}` to prevent `"batch"` being matched as a UUID path param.
