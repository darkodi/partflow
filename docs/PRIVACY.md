# Privacy and security review

Status after step 5.4. This lists what personal data PartFlow holds, where it goes, what protects it
and what is still missing.

## 1. Personal data inventory

| Data | Where it lives | Why we need it | Who can read it |
|---|---|---|---|
| Email address | `users.email` (PostgreSQL) | log in, identify the account | the user (`/auth/me`), the database |
| Password | nowhere. Only an Argon2id hash in `users.password_hash` | verify login | never returned by any endpoint |
| Login token (JWT) | held by the client. Not stored by the server | prove who is calling | the client. It holds a user id and a role, no email |
| Client IP address | the web server's own access log (uvicorn) | operations | operators |
| Audit events (DynamoDB) | user id, role, order id, action, status change | accountability: who did what | buyers and admins by order, admins by user |
| Orders, order lines, suppliers | PostgreSQL, single orders also in Redis for 60 s | the business itself | by role and company, see below |

Orders hold part numbers and quantities, no personal data. That is why Redis, and later DynamoDB audit
events, can hold them without extra privacy work. Keep it that way: **do not add names, phone numbers
or addresses to orders or audit events without revisiting this document.**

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
| No CORS rules | none today. Needed when the React UI is added | allow only the UI's origin |
| Log retention not configured | logs kept forever | set retention when CloudWatch is added (Module 7) |
