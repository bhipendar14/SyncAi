# Operations

## Configuration and deployment

- Provide all six distinct bearer tokens through the deployment platform's secret manager: `ALDER_FEED_TOKEN`, `BIRCH_FEED_TOKEN`, `ALDER_OPS_TOKEN`, `ALDER_FIN_TOKEN`, `BIRCH_OPS_TOKEN`, and `BIRCH_FIN_TOKEN`. The service fails startup if any are missing or duplicated.
- Use high-entropy, unique tokens. Never use `.env.example` or local Compose values outside development. Rotate exposed tokens immediately and restart all application instances.
- Set `DATABASE_URL` to the app's PostgreSQL connection URL. For Neon, the transaction-pooling endpoint is suitable for the app. Set `DIRECT_DATABASE_URL` to a direct endpoint for migrations.
- Keep secrets out of logs, source control, build contexts, and container images. `.env` and `.env.*` are Git-ignored (except the committed `.env.example`) and Docker-ignored.
- The Compose setup is for local development. It uses local PostgreSQL credentials and binds published ports to localhost; do not use it as a production deployment.

## Database connections and migrations

- Run `python -m scripts.migrate` as a deployment step before starting new app instances. It applies numbered SQL migrations in order, recording each filename and SHA-256 checksum in `schema_migrations`. An applied migration whose contents change causes an explicit error.
- Each migration and its tracking row are committed atomically. Use a direct PostgreSQL connection for migrations, not Neon's transaction pooler.
- `DATABASE_POOL_MAX_SIZE` controls the psycopg pool size per process. Ensure the total across app instances fits the database connection budget.
- Connections are checked when checked out of the pool. A transient psycopg operational/interface error retries the database operation once. Persistent database errors return HTTP 503 with a generic response; logs contain the error class, not request evidence or token values.
- If disconnects recur, investigate PostgreSQL/Neon service health, network stability, SSL configuration, and the configured connection URLs. A 503 indicates the service could not complete its database operation.

## Ingestion guarantees

Each event is processed in one PostgreSQL transaction. Transaction-scoped advisory locks serialize writes to the same company/document and event ID, including before document rows exist. Exact event retries are idempotent, duplicate revisions are recorded, conflicting event IDs or revisions return 409, and stale revisions cannot replace newer state. A withdrawal is a tombstone with supplier and evidence fields cleared.

If a connection drops during ingestion, retrying the same request is safe: the event ID is checked before writes, so a committed first attempt is recognized as a retry.

## Authentication and evidence access

- Feed identities can submit events; operations and finance identities can ask questions. A wrong role returns 403; a missing or invalid token returns 401.
- Company IDs and roles are derived from the bearer token and never accepted from request bodies.
- Answers accept only `"What are the payment terms?"`, ignoring case and surrounding whitespace. Unsupported questions return 400; invalid request shapes return 422.
- Operations can see operations-visible documents only. Finance can see operations- and finance-visible documents. Company scoping and latest-revision filtering apply before evidence is returned; a withdrawal or restricted latest revision never falls back to older evidence.
- Do not log request bodies, excerpts, bearer tokens, or answer citations. API responses contain evidence only for the authenticated company and role.

## Fixture replay and recovery

`python -m scripts.replay_fixtures` loads local `.env` values when available and reads `fixtures/events.jsonl` one line at a time. It sends only each record's `event` object, selects the matching company feed token, logs response status/body, and continues after expected 409 conflicts. Other non-200 responses and transport failures make the command exit non-zero. Exact event replays are safe.

Tests require explicitly configured `TEST_DATABASE_URL` and `TEST_DIRECT_DATABASE_URL`, and truncate `documents` and `document_events`. Use a dedicated disposable test database only—never a production database or a database containing data you need to preserve.

For GitHub publishing, commit `.env.example`, not `.env`; verify ignored environment files and review staged files for secrets before pushing.
