# PartFlow

[![CI](https://github.com/darkodi/partflow/actions/workflows/ci.yml/badge.svg)](https://github.com/darkodi/partflow/actions/workflows/ci.yml)

A small supply-chain service: buyers create and confirm purchase orders,
suppliers send shipment notices and upload documents.

Built as a learning and reference project. Stack: Python 3.12, FastAPI, PostgreSQL,
Redis, DynamoDB, S3, SQS, a Lambda-shaped worker, Docker, Kubernetes (local), AWS CDK, React + TypeScript.
Everything runs locally; nothing is deployed to AWS.

## Quick start

```bash
uv sync                                  # install dependencies
cp .env.example .env                     # then set the password and a JWT_SECRET (see the file)
docker compose up -d                     # start Postgres, Redis (cache) and LocalStack (a fake AWS)
uv run --env-file .env alembic upgrade head                          # create the tables
uv run --env-file .env python -m app.cli init-audit-table             # DynamoDB table (in LocalStack)
uv run --env-file .env python -m app.cli init-queues                  # SQS queues + dead-letter queue (LocalStack)
uv run --env-file .env python -m app.cli init-bucket                  # S3 documents bucket (LocalStack)
uv run --env-file .env python -m app.cli run-relay                    # outbox -> queue (Ctrl+C stops)
uv run --env-file .env python -m app.cli run-worker                   # process shipment notices (Ctrl+C stops)
uv run --env-file .env python -m app.cli create-supplier --name "Acme Cells"
uv run --env-file .env python -m app.cli create-user --email buyer@example.com --role buyer
uv run --env-file .env uvicorn app.main:app --reload    # API docs at http://127.0.0.1:8000/docs
```

### As a container

One image runs everything; only the command differs (see the comments in `Dockerfile`):

```bash
docker build -t partflow:dev .
docker run --rm --network host --env-file .env partflow:dev                              # the API
docker run --rm --network host --env-file .env partflow:dev python -m app.cli run-worker # the worker
docker run --rm --network host --env-file .env partflow:dev python -m app.cli run-relay  # the outbox relay
docker run --rm --network host --env-file .env partflow:dev alembic upgrade head         # migrations
```

`--network host` lets the container reach the Compose services on `localhost` (Linux). The image
is two-stage, pinned by digest, runs as a non-root user, has no dev tools, and carries no `.env`
(`.dockerignore`): settings arrive as environment variables when it runs. The OS packages are
updated at build time; a Trivy scan reported 0 fixable HIGH/CRITICAL findings.

### Kubernetes (local, free)

A throwaway cluster on your laptop with [kind](https://kind.sigs.k8s.io/) (Kubernetes inside a
Docker container; no AWS, no cost). Needs `kind` and `kubectl` on your PATH.

```bash
kind create cluster --config k8s/kind-config.yaml    # the cluster "partflow"
kubectl --context kind-partflow get nodes            # one node, Ready
kind delete cluster --name partflow                  # remove it again
```

The cluster publishes one port, `127.0.0.1:8081`, to your machine only.

Only the **API** runs in the cluster (2 pods behind a Service). Postgres, Redis and LocalStack stay
in Compose, and the worker, the outbox relay and the web app run on your machine, as in the quick start.

Deploy the API:

```bash
docker build -t partflow:dev . && kind load docker-image partflow:dev --name partflow
docker network connect partflow_default partflow-control-plane   # lets pods reach the Compose services
kubectl --context kind-partflow apply -f k8s/namespace.yaml -f k8s/configmap.yaml
uv run --env-file .env python k8s/make_secret.py | kubectl --context kind-partflow apply -f -
kubectl --context kind-partflow apply -f k8s/networkpolicy.yaml
kubectl --context kind-partflow apply -f k8s/migrate-job.yaml      # first deploy: create/upgrade the tables
kubectl --context kind-partflow apply -f k8s/deployment.yaml -f k8s/service.yaml
curl http://127.0.0.1:8081/ready
```

New version (migrate first, then roll out; a Job cannot be edited, so delete the old one):

```bash
kubectl --context kind-partflow -n partflow delete job partflow-migrate --ignore-not-found
kubectl --context kind-partflow apply -f k8s/migrate-job.yaml
kubectl --context kind-partflow -n partflow wait --for=condition=complete job/partflow-migrate
kubectl --context kind-partflow -n partflow rollout restart deployment/partflow-api
```

If a rollout goes wrong: `kubectl -n partflow rollout undo deployment/partflow-api`. The Secret is
built from your `.env` through a pipe (never a file, never in git). `docker compose down` removes
the Compose network, so repeat the `docker network connect` after the next `up`.

Good to know:
- The pods run as a non-root user with a read-only filesystem, no Kubernetes credentials and a
  NetworkPolicy (only DNS and the three backend ports go out; the migration Job may reach only DNS
  and Postgres). Checkov: 172 checks pass; the 6 left are the same 3 findings on the API and on the
  Job, accepted on purpose (no registry yet, so no image digest or `Always` pull; settings arrive
  as environment variables, not files). A new pod can take a few seconds before its policy is active.
- Two health checks: `/health` (liveness, shallow: restart me if I am dead) and `/ready`
  (readiness: can I reach the database? If not, no traffic, no restart). A broken version never
  gets traffic: its pod stays `0/1` while the old pods keep serving. A short `preStop` pause lets
  routing catch up before a pod shuts down.
- Document upload from a browser does not work against the in-cluster API: its upload links name
  `localstack:4566`, which only Docker can resolve. Use the API on port 8000 for that.
- Shipment notices sent to the in-cluster API still need `run-relay` and `run-worker` on your
  machine: the API saves the notice and an outbox row, and the relay and worker do the rest.

Checks (the same ones CI runs): `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`,
`uv run pytest --cov`. The integration tests start a throwaway PostgreSQL with testcontainers, so
Docker must be running (it is not your Compose database). No Docker? Skip them with
`uv run pytest -m "not integration"`.

Accounts are created by an operator with the CLI. The password is typed at a prompt, and there is
no public sign-up on purpose. A `supplier` user must be linked to a company:
`--role supplier --supplier-id 1`.

## API (current)

| Method | Path | Who | What it does |
|---|---|---|---|
| GET | `/health` | anyone | liveness check (shallow) |
| GET | `/ready` | anyone | readiness check (database reachable; 503 if not) |
| POST | `/auth/login` | anyone | email + password in, short-lived JWT out (401 if wrong) |
| GET | `/auth/me` | any user | who am I (`Authorization: Bearer <token>`) |
| POST | `/orders` | buyer, admin | create a purchase order (201) |
| GET | `/orders?limit=&offset=` | any user | list orders, paginated. Suppliers see only their own company's |
| GET | `/orders/{id}` | any user | fetch one order. A supplier gets 404 for another company's order |
| POST | `/orders/{id}/confirm` | buyer, admin | confirm a draft order (409 if not allowed) |
| POST | `/orders/{id}/cancel` | buyer, admin | cancel an order (409 if already cancelled) |
| GET | `/orders/{id}/audit` | buyer, admin | history of one order, oldest first |
| GET | `/audit?actor_id=` | admin | everything one user did, newest first |
| POST | `/orders/{id}/shipments` | supplier (own orders) | announce a shipment: saved as RECEIVED together with an outbox message (the relay queues it), `202` |
| GET | `/orders/{id}/shipments` | anyone who may see the order | its shipments with status (RECEIVED, CONFIRMED, REJECTED) |
| GET | `/orders/{id}/documents` | anyone who may see the order | the order's documents (name, type, date) |
| POST | `/orders/{id}/documents` | supplier (own orders) | get a 5-minute signed form to upload a file straight to S3 |
| GET | `/orders/{id}/documents/{doc}/download` | any user who can see the order | get a 60-second signed download link |

401 means "not logged in" (missing, bad or expired token). 403 means "logged in, but this role
may not do that".

## Design notes

- Input is validated at the edge (Pydantic): unknown fields are rejected, part numbers are normalized.
- Business rules (order status transitions) live in the domain model, not in the endpoints.
- Storage sits behind a repository interface: an in-memory store for tests, PostgreSQL for real use.
- Authorization has two layers: roles decide which actions a user may try, and ownership decides
  which records they may see. The supplier filter is part of the SQL query, so other companies' rows
  are never loaded and paging stays correct.
- `GET /orders/{id}` uses cache-aside with Redis (60 s TTL): read the cache, on a miss read Postgres
  and store the order. Changes clear the cached copy. Writes decide on a fresh database read, and
  the ownership check runs on every request, so a cache hit never leaks another company's order.
  If Redis is down the API keeps working from Postgres. Leave `REDIS_URL` unset to run without it.
- Privacy: logs never hold bodies, emails, tokens or password hashes, and the log formatter masks any that slip
  through. See [docs/PRIVACY.md](docs/PRIVACY.md) for the data inventory, the controls and the known gaps.
- The audit log is designed in DynamoDB from its two questions (history of an order, actions of a user):
  partition key `order_id`, sort key `ts`, and a `by_actor` index. A Query reads only the matching rows.
  Events are written by conditional puts, so an event can never be overwritten, and only ids and statuses are
  stored. If DynamoDB is down the order change still succeeds and the failure is logged.
  Table creation is a CLI command that refuses to run against real AWS unless `--allow-aws` is given.
- Shipment notices use a transactional outbox: the shipment and a "send this to the queue" row are saved in one
  transaction, and `run-relay` delivers them to SQS. A crash or a queue outage cannot leave a saved notice unqueued.
- Every request gets an `X-Request-ID`, which appears in every log line. Logs never contain request bodies.
- Errors are mapped in one place: 409 for state conflicts, 422 without echoing client input, a generic 500 with a request id.

The web dashboard (React + TypeScript, types generated from the API) is in [web/](web/README.md).

How it fits together, and the trade-offs (idempotency, retries, outbox, cache, connection math):
[docs/design.md](docs/design.md). Worked root-cause examples (DLQ spike, stale cache, pool exhaustion,
a lost queue message): [docs/troubleshooting.md](docs/troubleshooting.md).

## Roadmap

Each step is one commit, tagged `module-N.M`, so the history reads as a learning path.

- [x] 0: project skeleton (uv, ruff, mypy, pytest, Docker Compose)
- [x] 1: Python for backend (models, decorators, generators, async)
- [x] 2: FastAPI (routing, schemas, dependency injection, error handling)
- [x] 3: PostgreSQL, SQLAlchemy, Alembic (schema, migrations, idempotent shipments)
- [x] 4: DynamoDB audit log
- [x] 5: auth (JWT, roles), Redis caching, privacy
- [x] 6: testing with real services (testcontainers, end to end), CI
- [x] 7: AWS (SQS, DLQ, worker, S3 presigned URLs, CDK app: synth only, not deployed)
- [x] 8: Docker and Kubernetes (8.1 image, 8.2 kind cluster, 8.3 API deployment, 8.4 readiness check, migration Job, safe rollouts; local only)
- [x] 9: React + TypeScript UI (9.1 typed client, 9.2 shipment list endpoint, 9.3 sign-in and orders dashboard, 9.4 shipment notice form and confirm/cancel buttons, 9.5 document upload and download)
- [x] 10: design doc and troubleshooting drills (docs/design.md, docs/troubleshooting.md)
- [x] 11: hardening (11.1 transactional outbox: shipment and queue message saved together, a relay sends them)

Not done on purpose: a real AWS deploy, the worker packaged as a Lambda, and the interview notes.
