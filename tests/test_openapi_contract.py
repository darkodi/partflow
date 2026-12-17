"""The web app's API contract (web/openapi.json) must match what the API really serves."""

from pathlib import Path

from scripts.export_openapi import openapi_text

COMMITTED = Path(__file__).parent.parent / "web" / "openapi.json"


def test_the_committed_openapi_file_is_current() -> None:
    assert COMMITTED.read_text(encoding="utf-8") == openapi_text(), (
        "The API changed. Regenerate the contract and the TypeScript types:\n"
        "  uv run python scripts/export_openapi.py web/openapi.json\n"
        "  (cd web && npm run gen:api)"
    )
