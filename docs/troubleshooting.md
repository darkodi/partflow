# Troubleshooting drills: from symptom to root cause

Four worked examples of "something is wrong in production, find out why". The log lines are
**constructed examples** (no real incident), but they use the exact formats PartFlow writes:

```
<time> <LEVEL> [<request id>] <logger>: <message>
```

Two facts about PartFlow's logs shape every investigation below. By design they carry **error
types, ids and statuses only**: no request bodies, no exception text, no personal data
([PRIVACY.md](PRIVACY.md)). So you correlate with ids (`request_id`, `message_id`, `order_id`)
and then look at the data stores, instead of reading secrets out of a log line.

## The method (the same five questions every time)
1. **What changed?** A deploy, a policy change, traffic, a migration. Most incidents start there.
2. **What is the scope?** One user, one order, one message, or everything?
3. **Which layer?** Client, API, database, cache, queue, worker, AWS permissions.
4. **Find the first error, not the loudest.** A thousand timeouts are usually one earlier cause.
5. **Prove it, fix it, then stop it coming back:** a test, an alarm, or a limit.

---

## Drill 1: the dead-letter queue alarm fires

**Symptom.** The CloudWatch alarm "DLQ not empty" goes off. Suppliers say nothing is wrong yet.

**Evidence** (worker logs, one batch):
```
10:02:11 ERROR [-] app.worker.shipments: Notice failed message_id=7f3a... error=OperationalError
10:02:11 ERROR [-] app.worker.shipments: Notice failed message_id=91bc... error=OperationalError
10:02:12 ERROR [-] app.worker.shipments: Notice failed message_id=c04d... error=OperationalError
10:02:41 ERROR [-] app.worker.shipments: Notice failed message_id=7f3a... error=OperationalError
```
DLQ depth: 3 and rising. Order data looks fine.

**Reasoning.**
- *Many different messages, the same error type* means a **dependency** is broken, not the messages.
  `OperationalError` is SQLAlchemy saying "the database is unreachable or refusing me".
- The opposite pattern is **one message** failing with `ValidationError` while the rest succeed: a
  *poison message* (bad data). Retrying it never helps. The DLQ is exactly where it should end up.
- `7f3a...` appears twice, 30 s apart: that is the visibility timeout. After the 3rd try it moves to
  the DLQ ([design.md](design.md), "Retries").

**Root cause (this example).** The database restarted during maintenance. The worker's retries ran
out before it came back.

**Fix now.** Check the database is healthy, then **redrive**: move the messages from the DLQ back to
the main queue. This is safe because the worker is idempotent (a repeat changes nothing). AWS has an
API for it (`sqs.start_message_move_task(SourceArn=<dlq arn>)`, destination defaults to the original
queue) and a "Start DLQ redrive" button in the console.

**Fix for good.** Retries are only 3 within about 90 s. For a temporary outage, give the queue more
receives or a delay. And never redrive blindly: first look at *one* message to see if it is poison.

---

## Drill 2: users see an old order status

**Symptom.** A buyer cancels an order. For up to a minute, a supplier's screen still shows
`CONFIRMED`, then it corrects itself.

**Evidence.**
```
10:15:03 INFO [a1..] app.core.middleware: POST /orders/5e0c.../cancel -> 200 in 21.4 ms
10:15:09 INFO [b2..] app.core.middleware: GET /orders/5e0c... -> 200 in 2.1 ms
```
No warnings, no errors. The second request is suspiciously fast (2 ms: it never touched Postgres).

**Reasoning.**
- **No errors at all** is the clue: nothing is broken, something is *outdated*.
- Correcting itself after about 60 s matches the cache TTL (`CACHE_TTL_SECONDS`, default 60).
- Compare the three sources of truth: the database row (`SELECT status FROM purchase_orders ...`),
  the cached value (`GET partflow:order:<id>` in Redis, `TTL` shows seconds left), and the API.
  Database says `CANCELLED`, Redis says `CONFIRMED`: the key was **not deleted on write**.

**Root cause (this example).** A new code path changed the order status with a direct SQL update
instead of going through `CachedOrderRepository.save()`, which is the only place that deletes the key.

**Fix.** Make every write go through the repository. As a stopgap, delete the key.

**Why the design limits the damage.** The cancel itself ran on a fresh read, and the worker also
decides on a fresh read, so a stale cache can mislead a *screen* but never a *decision*. That is why
`fresh=True` exists. A test that writes through every path and then reads through the cache keeps
this from coming back.

**Related, rarer case:** a reader loads the old order just before the write's delete and stores it
just after. Also bounded by the TTL: at most 60 s.

---

## Drill 3: everything gets slow, then returns 500

**Symptom.** After a traffic spike, requests take about 10 seconds, then fail with 500.

**Evidence.**
```
14:30:12 INFO  [c3..] app.core.middleware: GET /orders -> 500 in 10012.7 ms
14:30:12 ERROR [c3..] app.core.errors: Unhandled error
sqlalchemy.exc.TimeoutError: QueuePool limit of size 5 overflow 10 reached,
connection timed out, timeout 10.00
```

**Reasoning.**
- The number **10.0 s** matches `pool_timeout=10`: requests waited the full time for a connection
  and gave up ([app/db/session.py](../app/db/session.py)). The pool is 5 + 10 overflow = **15 per
  process**. All 15 were busy.
- Ask the database who holds them:
  `SELECT state, count(*) FROM pg_stat_activity WHERE datname = 'partflow' GROUP BY state;`
  - many **`active`**: queries are slow (missing index, big scan). Look at the slowest queries.
  - many **`idle in transaction`**: sessions opened and never finished (a leak). Look for code that
    skips the session cleanup.
  - total near `max_connections` and the error `too many clients already`: **too many pools**.
    The arithmetic is in [design.md](design.md): 4 API pods x 15 plus 10 workers x 15 = 210 against 100.

**Root cause (this example).** A new worker scaled to 10 copies, each with a 15-connection pool,
and used up the database's connections, so the API could not get any.

**Fix now.** Reduce the worker's concurrency. **Fix for good.** Give the worker a pool of 1 (it handles
one message at a time), cap its concurrency on the queue trigger, and add a connection pooler
(RDS Proxy or PgBouncer) as the system grows. Alert on connections used versus the limit.

**Note on health checks.** `/health` only says "the process is alive"; it does not check the
database, and it is meant that way (a liveness probe that failed when the database did would make
Kubernetes restart every healthy pod). During this incident it would still answer `ok`. `/ready`
runs `SELECT 1`: while the database is unreachable it answers 503, and Kubernetes stops sending
traffic to that pod without restarting it. It cannot fix an exhausted pool by itself, but it keeps
requests away from pods that cannot serve them.

---

## Drill 4: "I sent a shipment notice hours ago and it is still pending"

**Symptom.** One supplier complains. The order page shows the shipment as `RECEIVED`. Nothing in the
DLQ, no alarm.

**Evidence** (relay logs, found by looking for the outbox first):
```
09:41:07 ERROR   [-] app.queue.shipments: Queue send failed: ClientError
09:41:07 WARNING [-] app.outbox: outbox relay: queue unavailable, will retry
09:41:09 ERROR   [-] app.queue.shipments: Queue send failed: ClientError
09:41:09 WARNING [-] app.outbox: outbox relay: queue unavailable, will retry
```
and in the database:
```sql
SELECT count(*), min(created_at) FROM outbox WHERE sent_at IS NULL;
--  count |          min
--     37 | 2026-12-22 09:12:40+00
```

**Reasoning.**
- A shipment is saved **together with** an outbox row (one transaction), so the notice itself cannot
  be lost. `RECEIVED` for hours means the message is stuck somewhere after the database.
- Follow the message, one hop at a time:
  1. **Unsent rows in the outbox, growing, with warnings in the relay log:** the *queue* is the
     problem (outage, permissions, wrong queue name). The relay keeps retrying by itself.
  2. **Unsent rows, growing, and no relay log lines at all:** the *relay is not running*. Nothing is
     broken in the data; start `run-relay`. This is the new thing to monitor: the number of unsent
     rows and the age of the oldest one.
  3. **Outbox empty (all `sent_at` set) but the shipment is still `RECEIVED`:** the message *was*
     queued. Look at the queue, the worker and the DLQ (Drills 1 and 3).
- Find the stuck shipments: `SELECT order_id, tracking_no, created_at FROM shipments WHERE status = 'RECEIVED' AND created_at < now() - interval '15 minutes';`

**Root cause (this example).** An IAM change removed the relay's permission to send to the queue.
The API kept answering 202 the whole time, because with the outbox it never talks to the queue.

**Fix.** Restore the permission. The relay drains the backlog on its next round, oldest first. Nothing
has to be re-sent by hand, and a duplicate is harmless because the worker is idempotent.
**Fix for good.** Alert on the age of the oldest unsent outbox row (not built yet: today you would find it by running the query above).

**History.** Before the outbox (Module 11.1), the API saved the shipment and then sent to SQS as two
separate steps. A failure in between left a `RECEIVED` row and no message, and only the supplier
retrying could repair it. That gap is what the outbox closed.

---

## What to say about it in an interview
"I look at what changed, narrow the scope, and find the layer. PartFlow's logs deliberately hold
only ids and error types, so I follow an id into the database or queue instead of grepping for
data. The failures I have thought through are a DLQ spike (dependency or poison message?), stale
cache (no errors is the clue), pool exhaustion (the number in the error matches a setting), and a
message stuck between the database and the queue (the dual-write gap, which I closed with a transactional outbox, and which I would monitor by the age of the oldest unsent row)."
