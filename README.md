# PartFlow

A small supply-chain service: buyers create purchase orders, suppliers confirm them,
send shipment notices and upload documents.

Built as a learning and reference project. Stack: Python 3.12, FastAPI, PostgreSQL,
Redis, DynamoDB, S3, SQS + Lambda, Docker, Kubernetes, AWS CDK, React + TypeScript.

## Quick start

```bash
uv sync                      # install dependencies
cp .env.example .env         # then edit the password
docker compose up -d         # start Postgres (only needed with STORAGE_BACKEND=postgres)
uv run pytest                # tests
uv run ruff check . && uv run mypy   # lint + type-check
uv run uvicorn app.main:app --reload # run the API, docs at http://127.0.0.1:8000/docs
```

## API (current)

| Method | Path | What it does |
|---|---|---|
| GET | `/health` | liveness check |
| POST | `/orders` | create a purchase order (201) |
| GET | `/orders?limit=&offset=` | list orders, paginated |
| GET | `/orders/{id}` | fetch one order |
| POST | `/orders/{id}/confirm` | confirm a draft order (409 if not allowed) |
| POST | `/orders/{id}/cancel` | cancel an order (409 if already cancelled) |
| POST | `/auth/login` | email + password in, short-lived JWT out (401 if wrong) |
| GET | `/auth/me` | who am I (needs `Authorization: Bearer <token>`) |

Orders are stored in memory by default. To use PostgreSQL instead, set `STORAGE_BACKEND=postgres`
and `DATABASE_URL` in `.env` (see `.env.example`), create the tables with
`uv run alembic upgrade head`, and create a supplier row first (orders reference suppliers).

Login needs users, which live in PostgreSQL. Set `JWT_SECRET` (see `.env.example`), then create one
with `uv run python -m app.cli create-user --email you@example.com --role buyer` (it prompts for
the password; there is no public sign-up on purpose).

## Design notes

- Input is validated at the edge (Pydantic): unknown fields are rejected, part numbers are normalized.
- Business rules (order status transitions) live in the domain model, not in the endpoints.
- Storage sits behind a repository interface, so the in-memory store can be swapped for Postgres.
- Every request gets an `X-Request-ID`, which appears in every log line. Logs never contain request bodies.
- Errors are mapped in one place: 409 for state conflicts, 422 without echoing client input, a generic 500 with a request id.

## Roadmap

Each step is one commit, tagged `module-N.M`, so the history reads as a learning path.

- [x] 0: project skeleton (uv, ruff, mypy, pytest, Docker Compose)
- [x] 1: Python for backend (models, decorators, generators, async)
- [x] 2: FastAPI (routing, schemas, dependency injection, error handling)
- [x] 3: PostgreSQL, SQLAlchemy, Alembic (schema, migrations, idempotent shipments)
- [ ] 4: DynamoDB audit log
- [ ] 5: auth (JWT, roles), Redis caching, privacy
- [ ] 6: testing with real services, CI
- [ ] 7: AWS (SQS, Lambda, S3, CDK)
- [ ] 8: Docker and Kubernetes (local `kind`)
- [ ] 9: React + TypeScript UI
