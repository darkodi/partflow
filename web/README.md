# PartFlow web

A small React + TypeScript dashboard for the PartFlow API.

```bash
# 1. start the API (from the repo root)
uv run --env-file .env uvicorn app.main:app --reload

# 2. start the web app (from this folder)
npm install --ignore-scripts
npm run dev            # http://localhost:5173
```

The browser calls `/api/...` on the dev server, which forwards to the API (`vite.config.ts`).
So the API needs no CORS setup. Another API address: `PARTFLOW_API=http://host:port npm run dev`.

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
