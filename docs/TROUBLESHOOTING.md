# Troubleshooting

## Package changes are not visible

The project intentionally installs non-editably for package realism. Reinstall after source changes:

```bash
uv sync --all-groups --no-editable --reinstall-package verifier-backed-agent-arena
```

## Browser executable is missing

```bash
uv run playwright install chromium
```

Linux CI or containers may need system packages:

```bash
uv run playwright install --with-deps chromium
```

## A run appears to stop submitting

Inspect agent budgets in the dashboard or result JSON. An agent explicitly abstains after exhausting
its cumulative token or action allocation. This is expected and remains journaled as an action.

## Resume rejects a manifest

Use the original `run-manifest.json` with its original database. Content identity validation rejects
manual edits. A reused idempotency key with different content is also rejected.

## The dashboard reports unavailable

Confirm `result.json` and the optional report path exist and validate. Query
`http://127.0.0.1:8000/api/health` and `/api/state`. The service does not read directly from a live
database, so regenerate the saved result after additional work.

## Shared lift is zero

This is a valid outcome for the deterministic baselines. Use more varied strategies, tasks, or
provider adapters before expecting a collaboration effect, and preserve isolated controls.
