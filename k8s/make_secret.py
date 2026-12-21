"""Print the Kubernetes Secret for PartFlow, built from your .env. Never stored in git.

    uv run --env-file .env python k8s/make_secret.py | kubectl apply -f -

The values go from your environment straight into kubectl through a pipe: not to a file, not
to the terminal, not into a command line (where `ps` would show them). Run it again after
changing .env.

Inside the cluster the databases have different addresses than on your laptop (the Compose
service names, and the containers' own ports), so the URLs are rebuilt here from the parts.
"""

import json
import os
import sys
from urllib.parse import quote

NAMESPACE = "partflow"
NAME = "partflow-secrets"


def need(name: str) -> str:
    value = os.environ.get(name, "")
    if not value:
        sys.exit(
            f"{name} is not set. Run this with: uv run --env-file .env python k8s/make_secret.py"
        )
    return value


def main() -> None:
    # quote(): a password with @ : / or % would otherwise break the URL.
    user = quote(need("POSTGRES_USER"), safe="")
    password = quote(need("POSTGRES_PASSWORD"), safe="")
    database = quote(need("POSTGRES_DB"), safe="")
    redis_password = quote(need("REDIS_PASSWORD"), safe="")
    secret = {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {"name": NAME, "namespace": NAMESPACE},
        "type": "Opaque",
        # stringData: we send plain text, Kubernetes stores it base64-encoded.
        "stringData": {
            "DATABASE_URL": f"postgresql+psycopg://{user}:{password}@postgres:5432/{database}",
            "REDIS_URL": f"redis://:{redis_password}@redis:6379/0",
            "JWT_SECRET": need("JWT_SECRET"),
            "AWS_ACCESS_KEY_ID": need("AWS_ACCESS_KEY_ID"),
            "AWS_SECRET_ACCESS_KEY": need("AWS_SECRET_ACCESS_KEY"),
        },
    }
    json.dump(secret, sys.stdout)


if __name__ == "__main__":
    main()
