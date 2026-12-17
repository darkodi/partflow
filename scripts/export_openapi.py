"""Write the API's OpenAPI description (its machine-readable contract) to a file.

    uv run python scripts/export_openapi.py web/openapi.json

The web app generates its TypeScript types from this file, so the browser code and the API can
never silently disagree about field names. A test fails if the committed file goes out of date.
"""

import json
import sys
from pathlib import Path
from typing import Any

from app.main import app


def openapi_text() -> str:
    spec: dict[str, Any] = app.openapi()
    return json.dumps(spec, indent=2, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "web/openapi.json")
    target.write_text(openapi_text(), encoding="utf-8")
    print(f"wrote {target}")
