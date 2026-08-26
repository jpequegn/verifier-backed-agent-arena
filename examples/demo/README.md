# Deterministic Demo Snapshot

`expected-summary.json` is the compact output of:

```bash
uv run agent-arena demo --output .arena/demo --seed 2026
```

The full generated database, result, report, and trajectory files are intentionally omitted because
they total several megabytes and can be reproduced without credentials. The snapshot records a null
shared-state lift for the current deterministic strategies; it is an expected measured result.
