# Synq AI FDE Service

A synchronous PostgreSQL-backed FastAPI service for ingesting supplier-document events and answering evidence-based payment-term questions. SQL is explicit in `app/service.py`; ingestion runs atomically with transaction-scoped advisory locks.

## Quick start with Docker Compose

1. Copy `.env.example` to `.env`. Replace all six token placeholders with distinct random values. Keep `.env` local; it is ignored by Git.
2. Start the API and local PostgreSQL:

   ```sh
   docker compose up --build
   ```

3. Check `http://localhost:8000/health`.
4. Replay the included events:

   ```sh
   docker compose exec app python -m scripts.replay_fixtures
   ```

Compose binds the API and database ports to localhost. Its PostgreSQL credentials and the sample tokens are for local development only. Do not expose this Compose stack or reuse its credentials in production.

## Local Python development

Use Python 3.12+, install the development dependencies, and copy `.env.example` to `.env` with unique local tokens:

```sh
python -m pip install -r requirements-dev.txt
python -m scripts.migrate
uvicorn app.main:app --env-file .env --reload
```

`DATABASE_URL` is used by the app's connection pool. `DIRECT_DATABASE_URL` is used by migrations; for Neon, point it to a direct connection rather than the transaction-pooling endpoint. The app connection URL may use Neon's transaction pooler.

To run only the local database with Compose, use `docker compose up -d db`. The local URLs in `.env.example` target that database.

## API

Send credentials in `Authorization: Bearer <token>`. Identity and company are derived from the token; they cannot be supplied in the request body.

- `GET /health` checks database availability.
- `POST /events` requires one of the feed tokens. Upserts require `supplier`, `visibility`, and `excerpt`; withdrawals must omit those fields.
- `POST /answers` requires an operations or finance token. The only supported question is `"What are the payment terms?"` (case-insensitive, surrounding whitespace ignored).

Example answer request:

```powershell
$localConfig = Get-Content .env | ConvertFrom-StringData
$headers = @{ Authorization = "Bearer $($localConfig.ALDER_OPS_TOKEN)" }
$body = @{
  supplier = "Kite Bearings"
  question = "What are the payment terms?"
} | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "http://localhost:8000/answers" `
  -Headers $headers -ContentType "application/json" -Body $body
```

Request schemas reject unknown fields. Operations can see only operations-visible evidence; finance can see both visibility levels. Withdrawn or restricted latest revisions are never bypassed to reveal an older revision.

## Tests

Tests use real PostgreSQL and truncate `documents` and `document_events`. They require separate `TEST_DATABASE_URL` and `TEST_DIRECT_DATABASE_URL` settings and deliberately do not fall back to the app's database URLs.

For the local Compose database, create a dedicated test database:

```sh
docker compose up -d db
docker compose exec db createdb -U synq synq_test
```

Set these variables in `.env` (or your shell) to that test database, then run:

```sh
python -m pytest -q
```

Example local test URLs:

```dotenv
TEST_DATABASE_URL=postgresql://synq:synq@localhost:5432/synq_test
TEST_DIRECT_DATABASE_URL=postgresql://synq:synq@localhost:5432/synq_test
```

Never point the test URLs at a database containing data you need to preserve.

## GitHub publishing checklist

- Confirm `.env` is ignored with `git check-ignore -v .env`; commit `.env.example`, not `.env`.
- Rotate any token that has been shared or exposed, and replace the old value in your local `.env`.
- Review `git status` and the staged diff for credentials, database URLs, or other local files before pushing.
- Use unique production tokens from a secret manager; do not use example values or the local Compose database credentials.

See [OPERATIONS.md](OPERATIONS.md) for deployment, migration, access-control, and database-recovery guidance.
