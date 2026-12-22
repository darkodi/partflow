# Privacy and security review

First written at step 5.4 and reviewed again after Module 11.1 (documents, the web app, the outbox
and Kubernetes were added since). This lists what personal data PartFlow holds, where it goes, what
protects it and what is still missing.

## 1. Personal data inventory

| Data | Where it lives | Why we need it | Who can read it |
|---|---|---|---|
| Email address | `users.email` (PostgreSQL) | log in, identify the account | the user (`/auth/me`), the database |
| Password | nowhere. Only an Argon2id hash in `users.password_hash` | verify login | never returned by any endpoint |
| Login token (JWT) | held by the client. Not stored by the server | prove who is calling | the client. It holds a user id and a role, no email |
| Client IP address | the web server's own access log (uvicorn) | operations | operators |
| Audit events (DynamoDB) | user id, role, order id, action, status change | accountability: who did what | buyers and admins by order, admins by user |
| Orders, order lines, suppliers | PostgreSQL, single orders also in Redis for 60 s | the business itself | by role and company, see below |
| Document file names | `documents.filename` (PostgreSQL) | show what was uploaded | anyone who may see the order. **A supplier can type anything, including a person's name** |
| Document files | S3 (private, encrypted, versioned) | the business documents themselves | the uploader's order's viewers, through a 60 s signed link. **We do not look inside, so a file may hold personal data** |
| Outbox messages | `outbox.payload` (PostgreSQL) | queue the shipment notice reliably | operators. Order id and tracking number only |
| Login token in the browser | memory of the page only | keep the user signed in | the page. Never in `localStorage` or a cookie; a refresh signs out |
| Kubernetes Secret | the local cluster (built from `.env` by a pipe, never in git) | database password, JWT secret, keys | whoever can read the cluster. A Secret is base64, not encryption |

Orders hold part numbers and quantities, no personal data. That is why Redis, DynamoDB audit
events, queue messages and the outbox can hold them without extra privacy work. Keep it that way:
**do not add names, phone numbers or addresses to orders, audit events or queue messages without
revisiting this document.** Documents are the exception: file names and contents are chosen by
suppliers, so treat them as possibly personal (see the gaps below).

## 2. Controls in place

**Passwords and tokens**
- Argon2id hashing, a unique salt per password, a dummy hash for unknown emails so timing does not reveal accounts.
- Tokens expire after 30 minutes. The algorithm is pinned when verifying. The secret must be 32+ characters.
- The server reloads the user on every request, so a deleted user or changed role takes effect immediately.

**Access control**
- Roles decide the action (401 not logged in, 403 wrong role). Ownership decides the record: suppliers see only
  their own company's orders, and another company's order returns the same 404 as a missing one.
- The ownership check runs on every request, also on a cache hit. Redis holds the order, never the decision.

**Logging**
- Logs contain method, path, status code, time, request id and user ids. They never contain bodies,
  query strings, headers, emails or passwords. A test checks this for login and for tokens.
- Database error messages normally include the row values. `hide_parameters=True` removes them. We
  confirmed the problem first: without it, an `IntegrityError` message contained the email and the hash.
- Defence in depth: the log formatter masks anything shaped like an email, a JWT, an Argon2 hash or a
  password inside a URL, including in tracebacks. Cache errors log only the exception type, because the
  message can contain the Redis URL.

**Documents**
- Files go straight from the browser to a private, encrypted, versioned, HTTPS-only S3 bucket. The
  API only signs short-lived links (5 minutes to upload, 60 seconds to download) after the role and
  ownership checks. S3 itself enforces the file type (PDF, PNG, JPEG or CSV only), the 10 MiB limit and the exact key.
- The S3 key is built from ids the server made, never from the file name, so a hostile name cannot
  choose where a file lands. Every upload link handed out is written to the audit log.
- The bucket's CORS rule allows only the configured web origin (`DOCUMENTS_CORS_ORIGINS`, no `*`).

**Web app**
- The token lives in memory only, and everything from the API is shown as plain text (React
  escapes it). The web app needs no CORS on the API because the dev server proxies `/api`.

**Containers and Kubernetes (local)**
- The image runs as a non-root user with no secrets inside it. Pods have a read-only filesystem, no
  Kubernetes credentials and a NetworkPolicy that lets them reach only DNS and the backends.

**Secrets**
- Real values live in `.env`, which git ignores. `.env.example` has placeholders only.
- A search of the whole git history found no real secret.
- Compose binds PostgreSQL and Redis to `127.0.0.1` only. Redis requires a password and keeps nothing on disk.

**Responses and input**
- Every response sends `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`.
- Input is validated at the edge, unknown fields are rejected, 422 errors do not echo the client's input,
  and 500 errors return a generic message plus a request id.
- There is no public sign-up. Accounts are created by an operator through the CLI.

## 3. Known gaps

| Gap | Risk | Planned fix |
|---|---|---|
| No limit on login attempts | password guessing | rate limit per IP and account at the gateway or in Redis |
| No token revocation or refresh tokens | a stolen token works until it expires (30 min) | keep tokens short. Add a deny-list in Redis if needed |
| uvicorn's own access log records client IPs | IP addresses are personal data | run with `--no-access-log` (our middleware already logs each request) and set a retention period |
| No way to delete or export a user | right to erasure and access requests | an admin command to delete or anonymise a user |
| API docs (`/docs`, `/openapi.json`) are public | shows the API surface | disable them in production |
| Any buyer sees all buyers' orders | over-broad access inside the company | a `created_by` column and a filter |
| HS256 token signing | one secret signs and verifies | move to ES256 when a second service must verify tokens |
| No HTTPS in local setup | tokens travel in clear text | the cloud load balancer terminates TLS |
| No CORS rules on the API | none today: the web app uses a same-origin proxy. A deployed web app on another address would need a rule | allow only that origin, or serve both from one address |
| Log retention not configured | logs kept forever. Nothing is deployed, so there is no CloudWatch log group yet | set retention when the app is deployed |
| Uploaded files are not scanned or inspected | a malicious or personal-data file is stored as is | virus scanning, and a rule on what suppliers may upload |
| File names are free text | a name can hold personal data and appears in lists | restrict or replace names with generated ones |
| No retention or deletion for documents | files and records stay until someone removes them (old S3 versions expire after 30 days) | a retention policy and an admin delete |
| Kubernetes Secrets are not encrypted at rest in `kind` | anyone with access to the cluster can read them | on AWS, encrypt secrets (KMS) or use Secrets Manager |
| The audit event is written after the database commit and fails open | a crash right after a commit can lose an event | send the audit event through the outbox too |
