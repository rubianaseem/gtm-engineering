# Contributing

## Local setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest tests/unit tests/integration -q
ruff check src tests examples
```

## Pull request checklist

1. Add or update unit tests under `tests/unit/` and integration tests under `tests/integration/`.
2. Keep connectors strictly read-only. Never add CRM write calls without an explicit human-approval boundary.
3. Add a short note in `changes/` describing the change.
4. Never commit real customer exports, credentials, or API tokens.
