# PartFlow design

A small supply-chain service. Buyers create and confirm purchase orders; suppliers announce
shipments and upload documents. This page explains how it is built, **why**, and what it costs.
Every claim points at code or a test, so you can check it.

## 1. The picture

```mermaid
flowchart LR
    Client[Buyer / Supplier] -->|HTTPS + JWT| API[FastAPI API]
    API -->|orders, users, shipments<br/>+ outbox row, one transaction| PG[(PostgreSQL<br/>source of truth)]
    API <-->|cache-aside, 60 s| Redis[(Redis<br/>optional cache)]
    API -->|audit events| DDB[(DynamoDB<br/>audit log)]
    PG -->|unsent outbox rows| Relay[Outbox relay]
    Relay -->|send notice| Q[[SQS shipments queue]]
    Q -->|batch| Worker[Worker<br/>Lambda-shaped]
    Q -. 3 failed tries .-> DLQ[[Dead-letter queue<br/>+ alarm]]
    Worker -->|settle shipment| PG
    Worker -->|audit event| DDB
    Client -. presigned URL, direct .-> S3[(S3 documents<br/>private, versioned)]
    API -->|creates presigned URL| S3
```

**The shipment path, step by step**

```mermaid
sequenceDiagram
    participant S as Supplier
    participant A as API
    participant P as PostgreSQL
    participant R as Relay
    participant Q as SQS
    participant W as Worker
    participant D as DynamoDB
    S->>A: POST /orders/{id}/shipments
    A->>P: one transaction: shipment RECEIVED + outbox row (idempotent)
    A-->>S: 202 Accepted
    R->>P: read unsent outbox rows
    R->>Q: send notice
    R->>P: mark row sent
    Q->>W: deliver (at least once)
    W->>P: RECEIVED -> CONFIRMED or REJECTED (only if still RECEIVED)
    W->>D: audit event (system actor)
    W->>Q: delete message
```

## 2. Decisions and trade-offs

### Postgres for orders, DynamoDB for the audit log
- **Orders** are relational: supplier, order, lines, foreign keys, constraints, transactions. Postgres.
- **The audit log** is append-only and read by two known questions: "what happened to order X?" and
  "what did user Y do?". That is a key-value access pattern: partition key `order_id`, sort key `ts`,
  and an index on `actor`. No scan is ever needed ([app/audit/table.py](../app/audit/table.py)).
- **Cost:** two databases to run, and no transaction across them (see "dual writes").

### Idempotency: the same message can arrive twice
SQS delivers **at least once**, and suppliers double-click. So every step is safe to repeat:
| Step | How it is made repeatable | Where |
|---|---|---|
| Save the notice | `tracking_no` is UNIQUE, `INSERT ... ON CONFLICT DO NOTHING`. Same order = harmless repeat; another order = error | `record_shipment` |
| Settle the shipment | `UPDATE ... WHERE status = 'RECEIVED'`: the database lets exactly one caller win | `PostgresShipmentStore.settle` |
| Audit event | written only by the call that won the settle, plus a conditional put that never overwrites | worker, `DynamoAuditLog.record` |

Why not "SELECT, then INSERT if missing"? Two requests can both see nothing and both insert. A
single atomic statement lets the database decide. Tests: `test_delivering_the_same_message_twice...`
and the real-Postgres tests in `tests/integration/`.

### Retries, the dead-letter queue, and what counts as a failure
- A received message is hidden for 30 s (visibility timeout). If the worker does not delete it, it
  reappears. After **3** receives it moves to the dead-letter queue (DLQ), kept 14 days, with a
  CloudWatch alarm on "DLQ not empty" ([infra/partflow_stack.py](../infra/partflow_stack.py)).
- **Partial batch failure:** the worker reports which messages failed, so one bad message does not
  make nine good ones repeat.
- **A bad notice is not a failure.** "The order was cancelled meanwhile" becomes status `REJECTED`
  with a reason. Retrying could never change that, so retrying would only fill the DLQ. The e2e sad
  path proves it: shipment `REJECTED`, message deleted, DLQ empty.
- **Cost:** a message that fails for a *temporary* reason (database down) is retried only 3 times in
  about 90 s. A longer outage parks it in the DLQ, where a human redrives it. Raising the count or
  adding a delay is the knob.

### Dual writes and the transactional outbox
The notice endpoint used to write to Postgres **and** send to SQS: two systems, no single
transaction around both. A crash or an SQS outage in between left a `RECEIVED` shipment with no
message, and it stayed `RECEIVED` forever unless the supplier happened to retry.
- **The fix (built, Module 11.1): the transactional outbox.** The endpoint inserts the shipment
  **and** an `outbox` row in the *same* Postgres transaction (one commit). Both exist or neither
  does. A small relay (`run-relay`) reads unsent rows, sends them to SQS and sets `sent_at`.
- **Bonus:** with Postgres the API no longer talks to SQS at all, so an SQS outage cannot fail a
  request, and the API needs no queue permission. The relay is the only sender.
- **Cost:** one more table, one more process to run and watch, and a delay of about a second or
  two between "accepted" and "queued". Delivery is **at least once**: if the relay dies after
  sending but before marking the row, the message is sent again. The worker is idempotent, so a
  duplicate is harmless.
- **Several relays are safe:** `SELECT ... FOR UPDATE SKIP LOCKED` lets each take different rows.
- **Things to watch:** the number of unsent rows and the age of the oldest one (a growing backlog
  means the relay or the queue is down). Sent rows are never deleted yet; a cleanup job would.
  A row with a payload the relay cannot read would block it; payloads are written by our own
  validated code, so this should not happen.
- **In-memory mode** (no database) still sends directly, because there is no transaction to join.
- **Same shape elsewhere, still open:** the audit event is written after the database commit and
  **fails open** (logged, never blocks the business action). So a crash right after a commit can
  lose an event. For a stricter audit trail, the audit event would also go through the outbox.

### Cache-aside with Redis
- Reads of `GET /orders/{id}` try Redis first (TTL 60 s). On a miss, read Postgres and store it.
- **Invalidation:** a write **deletes** the key (it does not update it), so the next read reloads the truth.
- **Decisions on real data:** confirm, cancel and the worker read with `fresh=True`, skipping the
  cache. Rules never run on a possibly stale copy.
- **Fails open:** if Redis is down, slow or returns garbage, it behaves like a miss. The cache is an
  optimization, never a dependency ([app/cache.py](../app/cache.py)).
- **Not cached:** lists (too many shapes to invalidate) and "not found" (it would hide a new order).
- **The remaining stale window:** a reader can load the old order just before a write, and store it
  just after the write's delete. That stale copy lives until its TTL, so at most 60 s. Acceptable for
  display, which is why decisions bypass the cache.

### Connection math (why pools need a budget)
Each API process keeps a pool: `pool_size=5` plus `max_overflow=10`, so **up to 15** connections
([app/db/session.py](../app/db/session.py)). Postgres allows 100 by default.
- 4 API pods x 15 = 60. Fine.
- Add a Lambda worker scaling to 10 concurrent copies, each with its own 15-connection pool: 150.
  Together that is **210 against a limit of 100**. New connections fail and requests time out
  (`pool_timeout=10`).
- **Fixes, cheapest first:** cap worker concurrency on the SQS trigger; give the worker a pool of 1
  (it handles one message at a time); put a connection pooler (RDS Proxy or PgBouncer) in front.
- **Known gap:** the worker and the relay reuse the API's pool settings. Making them configurable is a small change.

### Security choices
Least-privilege IAM written from the exact calls the code makes (a test fails if a policy gets a
wildcard), private versioned encrypted bucket, presigned URLs that carry only put/get, Argon2id
passwords, short-lived JWTs with a pinned algorithm, role and ownership checks on every endpoint,
no personal data in logs, queue messages or audit events. Details and gaps:
[PRIVACY.md](PRIVACY.md).

## 3. What is deliberately not here
- **No Postgres, API host or worker in AWS yet.** They cost money, and the CDK stack
  (`infra/`) defines and reviews only the cheap building blocks. Nothing has been deployed.
- **No redrive tooling, no Redis in the e2e test, and the audit log does not use the outbox.** Listed above as the next steps.
- **Kubernetes runs only the API** (plus a migration Job), on a local `kind` cluster. The worker,
  the relay and the web app run outside it, and nothing is deployed to AWS (`k8s/`, README).

## 4. How it is tested
| Layer | What | Where |
|---|---|---|
| Unit and API | in-memory fakes for stores and queue | most of `tests/` |
| AWS | moto, a pretend SQS, S3 and DynamoDB | `tests/test_*queue*`, `test_audit_*`, `test_document_*` |
| Real database | Postgres in a throwaway container, real migrations, constraints, the outbox and its relay | `tests/integration/` |
| End to end | HTTP in, relay and worker run, DB and audit log checked (happy, cancelled-order and late-relay paths) | `tests/integration/test_e2e.py` |
| Infrastructure | the CDK stack synthesized in memory; no wildcards, private bucket, DLQ after 3 tries | `tests/test_infra_stack.py` |

CI runs ruff, mypy (strict) and all of it on every push, plus a second job for the web app
(types generated from the API contract, tsc, lint, build). The Kubernetes manifests are not tested in
CI: they were checked by hand with a server-side dry run, Checkov and real rollouts on `kind`.
