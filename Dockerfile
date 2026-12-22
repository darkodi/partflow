# PartFlow image: ONE image runs the API, the worker and migrations (only the command differs).
#
#   docker build -t partflow:dev .
#   docker run --rm --network host --env-file .env partflow:dev        # the API
#   docker run --rm --network host --env-file .env partflow:dev python -m app.cli run-worker
#   docker run --rm --network host --env-file .env partflow:dev python -m app.cli run-relay
#   docker run --rm --network host --env-file .env partflow:dev alembic upgrade head
#
# --network host lets the container reach Postgres, Redis and LocalStack on "localhost" (Linux).
#
# Two stages. Stage 1 has the build tool (uv) and installs the libraries. Stage 2 is a plain
# Python image that receives only the finished libraries and our code: no uv, no compiler, no
# cache. Smaller, and less in it for an attacker to use.
#
# Base images are pinned by digest (the content hash), like our CI actions are pinned by commit:
# the tag "3.12-slim-trixie" can change under us, the digest cannot. Update them on purpose.

# ---- stage 1: build the virtual environment ---------------------------------------------
FROM ghcr.io/astral-sh/uv@sha256:fd279291e8bc9a27f105c097ecb4827625ef874b142a214bad13304dbeaaab91 AS build

# Use the image's own Python (stage 2 must have the same one, at the same path).
ENV UV_PYTHON_DOWNLOADS=0 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
WORKDIR /app

# Only the two dependency files first: this layer is rebuilt only when dependencies change, so
# editing our own code does not reinstall everything.
#   --locked              exactly the versions in uv.lock, fail if the lock is out of date
#   --no-default-groups   skip dev tools AND the 100 MB CDK library (both are default groups)
#   --no-install-project  libraries only; our code is not a package, it is just copied later
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-default-groups --no-install-project

# ---- stage 2: the image we run ----------------------------------------------------------
FROM python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

# Install the operating system's security fixes released since our pinned base image was made.
# (The digest pins the BASE; this brings it current at build time. Rebuild regularly.)
RUN apt-get update \
 && apt-get -y --no-install-recommends upgrade \
 && rm -rf /var/lib/apt/lists/*

# A normal user with no shell and no password. If someone breaks into the app they are not root.
RUN groupadd --system --gid 10001 partflow \
 && useradd --system --uid 10001 --gid partflow --no-create-home --shell /usr/sbin/nologin partflow

WORKDIR /app
COPY --from=build --chown=partflow:partflow /app/.venv /app/.venv
# Only what runs: the code, the migrations and the Alembic settings. (.dockerignore keeps .env,
# tests, docs and the web app out of the build, so no secret can end up in the image.)
COPY --chown=partflow:partflow app ./app
COPY --chown=partflow:partflow migrations ./migrations
COPY --chown=partflow:partflow alembic.ini ./

ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER partflow
EXPOSE 8000

# 0.0.0.0 = listen on every network inside the container (127.0.0.1 would be unreachable from
# outside it). No --reload: that is for development. Settings come from environment variables.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
