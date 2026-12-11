# PartFlow

A small supply-chain service: buyers create purchase orders, suppliers confirm them,
send shipment notices and upload documents.

Built as a learning and reference project. Stack: Python 3.12, FastAPI, PostgreSQL,
Redis, DynamoDB, S3, SQS + Lambda, Docker, Kubernetes, AWS CDK, React + TypeScript.

## Quick start

```bash
uv sync                      # install dependencies
cp .env.example .env         # then edit the password
docker compose up -d         # start Postgres
uv run pytest                # tests
uv run ruff check . && uv run mypy   # lint + type-check
```

See `PLAN.md` for the roadmap and `HANDOFF.md` for the design.
