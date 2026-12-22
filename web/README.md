# PartFlow web

A small React + TypeScript dashboard for the PartFlow API.

```bash
# 1. start the API and the two background processes (from the repo root, one terminal each)
uv run --env-file .env uvicorn app.main:app --reload
uv run --env-file .env python -m app.cli run-relay     # moves saved notices to the queue
uv run --env-file .env python -m app.cli run-worker    # confirms or rejects them

# 2. start the web app (from this folder)
npm install --ignore-scripts
npm run dev            # http://localhost:5173
```

The browser calls `/api/...` on the dev server, which forwards to the API (`vite.config.ts`).
So the API needs no CORS setup. Another API address: `PARTFLOW_API=http://host:port npm run dev`.
To use the API running in the local Kubernetes cluster, point it at `http://127.0.0.1:8081`
(document upload will not work there, see the main README).

## What you can do

1. **Sign in** with a user you created (`python -m app.cli create-user ...`). The app has no
   built-in accounts and never prefills a password.
2. **Orders**: the list you are allowed to see (a supplier sees only their own), with counts.
3. **Order detail**: lines, shipments with status (RECEIVED, CONFIRMED, REJECTED), and the audit
   history (buyers and admins only; suppliers get a note instead).

4. **Send a shipment notice** (suppliers only, and only on a CONFIRMED order): type a tracking
   number. The API answers 202 ("accepted") and saves it. The relay then queues it and the worker
   confirms or rejects it a moment later, so press Refresh to see the new status. Without the relay
   and the worker running, it stays RECEIVED. Sending the same notice twice is safe.

5. **Confirm or cancel an order** (buyers and admins): a DRAFT can be confirmed or cancelled, a
   CONFIRMED order can only be cancelled (it asks "are you sure?" first, because it cannot be
   undone and notices still waiting get rejected by the worker). A cancelled order has no buttons.
   The order list reloads so its counts stay right.

6. **Documents** (suppliers upload, anyone who sees the order can download): the browser asks
   the API for a signed upload form, then sends the file **straight to S3** (the bytes never pass
   through the API). For that the bucket needs a CORS rule for `http://localhost:5173`: run
   `python -m app.cli init-bucket` once (safe to repeat; set `DOCUMENTS_CORS_ORIGINS` for another
   address). Types come from the file extension; the limit is 10 MB, enforced by S3 itself.

## How sign-in works

- The token (JWT) is kept **in memory only** (`src/api/session.ts`). Never in `localStorage` or
  a cookie, so an injected script cannot simply read it. A page refresh signs you out.
- A middleware in `src/api/client.ts` adds `Authorization: Bearer ...` to every call.
- If the API answers 401 while you hold a token, the app drops it and shows the sign-in screen.
- Everything from the API is rendered as plain text (React escapes it). There is no
  `dangerouslySetInnerHTML` anywhere: supplier-supplied text such as tracking numbers is untrusted.

## Typed API client

The TypeScript types are **generated** from the API's OpenAPI contract, never written by hand:

```bash
uv run python scripts/export_openapi.py web/openapi.json   # from the repo root: the contract
npm run gen:api                                            # here: contract -> src/api/schema.d.ts
```

Change an endpoint, regenerate, and the compiler shows every screen that must change.
A backend test and a CI step fail if the committed contract or types are out of date.

## Checks

`npm run typecheck`, `npm run lint`, `npm run build` (all three also run in CI).
